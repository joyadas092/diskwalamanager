import os
import re
import json
import sqlite3
import asyncio
import threading
from pathlib import Path
from flask import Flask

from telethon import TelegramClient, events, Button
from telethon.errors import (
    FloodWaitError,
    PeerIdInvalidError,
    ChannelPrivateError,
    ChatWriteForbiddenError,
    ChatRestrictedError,
    UserBannedInChannelError,
    BotMethodInvalidError,
)
from telethon.tl.types import (
    MessageMediaPhoto,
    MessageMediaDocument,
    MessageEmpty,
)
from dotenv import load_dotenv

# ---------------- LOAD ENV ----------------

load_dotenv(Path(__file__).resolve().parent / ".env")

# Friend (Biswajit Puhan) Credentials with robust fallbacks
API_ID = int(os.getenv("FRIEND_API_ID") or os.getenv("API_ID") or 33637623)
API_HASH = os.getenv("FRIEND_API_HASH") or os.getenv("API_HASH") or "c8da4152b78f9c26e584c15c5cd50c29"
BOT_TOKEN = os.getenv("FRIEND_BOT_TOKEN") or os.getenv("BOT_TOKEN") or "9044225620:AAG0Vzs_n8Fpj78tdCvFGOz2BIO9MagqBi8"

def parse_admin_ids(*sources):
    """Parse comma, semicolon or whitespace-separated admin IDs from strings/numbers."""
    ids = set()
    for src in sources:
        if not src:
            continue
        for part in re.split(r"[,;\s]+", str(src).strip()):
            if part:
                try:
                    ids.add(int(part))
                except ValueError:
                    pass
    return ids or {8843461167, 6796879431}

# Supports multiple admin IDs e.g. "8843461167,6796879431"
ADMIN_USER_IDS = parse_admin_ids(
    os.getenv("FRIEND_ADMIN_ID"),
    os.getenv("FRIEND_ADMIN_IDS"),
    os.getenv("ADMIN_ID"),
    os.getenv("ADMIN_USER_ID"),
    os.getenv("ADMIN_USER_IDS"),
    os.getenv("LOG_USER_ID"),
    "8843461167, 6796879431"
)

# ---------------- CHANNEL ID NORMALIZER ----------------

def normalize_channel_id(cid):
    """
    Converts any Telegram channel representation (e.g. 1004348593557, 4311673067, -1004348593557)
    into a valid Telethon negative peer channel ID (-100...).
    """
    val = int(cid)
    if val < 0:
        return val
    s = str(val)
    if s.startswith("100") and len(s) > 10:
        return -int(s)
    return -int(f"100{s}")

# ---------------- CONFIG ----------------

def get_default_source_id(pipeline_key):
    pk = str(pipeline_key)
    env_var = (
        os.getenv(f"FRIEND_SOURCE_CHANNEL_{pk}")
        or os.getenv(f"SOURCE_CHANNEL_{pk}")
        or os.getenv("FRIEND_SOURCE_CHANNEL")
    )
    if env_var:
        try:
            return normalize_channel_id(env_var)
        except Exception:
            pass
    return normalize_channel_id(1003109840917)

DEFAULT_SOURCE_CHANNEL_ID_1 = get_default_source_id("1")
DEFAULT_SOURCE_CHANNEL_ID_2 = get_default_source_id("2")
DEFAULT_SOURCE_CHANNEL_ID_3 = get_default_source_id("3")

# 9 Child channels divided into 3 sets (3 channels each)
CHILD_CHANNEL_IDS = [
    normalize_channel_id("1004348593557"),
    normalize_channel_id("1004435071579"),
    normalize_channel_id("4311673067"),
]

CHILD_CHANNEL_IDS_2 = [
    normalize_channel_id("2675566732"),
    normalize_channel_id("3701061513"),
    normalize_channel_id("3976027352"),
]
CHILD_CHANNEL_IDS_3 = [
    normalize_channel_id("1004296766543"),
    normalize_channel_id("1004363910531"),
    normalize_channel_id("1004499066524"),
]

CONFIG_PATH = Path(__file__).resolve().parent / "friend_runtime_config.json"
DB_PATH = Path(__file__).resolve().parent / "friend_state.db"

MONGO_URI = (
    os.getenv("FRIEND_MONGO_URI")
    or os.getenv("MONGO_URI")
    or os.getenv("MONGODB_URI")
    or os.getenv("DATABASE_URI")
    or ""
).strip()
MONGO_DB_NAME = (os.getenv("FRIEND_MONGO_DB_NAME") or "diskwala_friend_bot").strip()

_mongo_collection = None
if MONGO_URI:
    try:
        from pymongo import MongoClient

        _mongo_client = MongoClient(MONGO_URI, serverSelectionTimeoutMS=5000)
        _uri_after_scheme = MONGO_URI.split("://", 1)[-1].split("?", 1)[0]
        _has_default_db = "/" in _uri_after_scheme and bool(_uri_after_scheme.split("/", 1)[1])
        _mongo_db = _mongo_client.get_default_database() if _has_default_db else _mongo_client[MONGO_DB_NAME]
        _mongo_client.admin.command("ping")
        _mongo_collection = _mongo_db["bot_config"]
        print(f"Connected to MongoDB ({_mongo_db.name}) for persistent state")
    except Exception as mongo_err:
        print(f"MongoDB init failed, falling back to SQLite/JSON: {mongo_err}")
        _mongo_collection = None

DEFAULT_RUNTIME_CONFIG = {
    "source_channels": {
        "1": DEFAULT_SOURCE_CHANNEL_ID_1,
        "2": DEFAULT_SOURCE_CHANNEL_ID_2,
        "3": DEFAULT_SOURCE_CHANNEL_ID_3,
    },
    "channels": {
        "1": list(CHILD_CHANNEL_IDS),
        "2": list(CHILD_CHANNEL_IDS_2),
        "3": list(CHILD_CHANNEL_IDS_3),
    },
    "disabled": {"1": [], "2": [], "3": []},
    "interval_minutes": {"1": 30, "2": 30, "3": 60},
    "post_qty": {"1": 1, "2": 1, "3": 2},
    "start_msg_id": {"1": None, "2": None, "3": None},
    "current_msg_id": {"1": None, "2": None, "3": None},
    "last_posted_id": {"1": None, "2": None, "3": None},
    "is_running": {"1": False, "2": False, "3": False},
    "channel_titles": {},
}

# ---------------- RUNTIME STATE ----------------

# -------- PIPELINE 1 --------
START_FROM_MSG_ID = None
INTERVAL_MINUTES = 30
POST_QTY = 1
IS_RUNNING = False

# -------- PIPELINE 2 --------
START_FROM_MSG_ID_2 = None
INTERVAL_MINUTES_2 = 30
POST_QTY_2 = 1
IS_RUNNING_2 = False

# -------- PIPELINE 3 --------
START_FROM_MSG_ID_3 = None
INTERVAL_MINUTES_3 = 60
POST_QTY_3 = 2
IS_RUNNING_3 = False

PIPELINE_TASKS = {"1": None, "2": None, "3": None}

SOURCE_ID_MISS_LIMIT = 150

runtime_config = {}
pending_admin_action = {}

# ---------------- TELETHON CLIENT ----------------

# Dedicated session name to avoid conflicts with manager.py
bot = TelegramClient("friend_bot", API_ID, API_HASH)


async def fetch_source_message(source_channel_id, message_id):
    """Fetch one message by id (GetMessages — not GetHistory). Bot must be admin in source channel."""
    result = await bot.get_messages(source_channel_id, ids=int(message_id))
    if isinstance(result, list):
        return result[0] if result else None
    return result


async def get_source_latest_message_id(source_channel_id):
    """Fetch the latest message ID currently in the source channel."""
    try:
        result = await bot.get_messages(source_channel_id, limit=1)
        if result and len(result) > 0:
            return result[0].id
    except Exception as err:
        print(f"Failed to fetch latest source id from {source_channel_id}: {err}")
    return None

# ---------------- FLASK KEEP ALIVE ----------------

app = Flask(__name__)

@app.route("/")
def home():
    return "Friend Bot Running", 200


@app.route("/health")
def health():
    return {"status": "ok", "bot": "friend_manager"}, 200


def run_web():
    port = int(os.getenv("PORT") or os.getenv("FRIEND_PORT") or 10000)
    try:
        app.run(host="0.0.0.0", port=port)
    except Exception as e:
        print(f"Flask keep-alive server could not bind to port {port}: {e}")

# ---------------- CONFIG HELPERS ----------------


def _load_from_sqlite():
    try:
        with sqlite3.connect(DB_PATH, timeout=10) as conn:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS kv_store (k TEXT PRIMARY KEY, v TEXT NOT NULL)"
            )
            row = conn.execute(
                "SELECT v FROM kv_store WHERE k = ?", ("runtime_config",)
            ).fetchone()
            if row:
                return json.loads(row[0])
    except Exception as err:
        print(f"SQLite load failed: {err}")
    return None


def _save_to_sqlite(data):
    try:
        with sqlite3.connect(DB_PATH, timeout=10) as conn:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS kv_store (k TEXT PRIMARY KEY, v TEXT NOT NULL)"
            )
            conn.execute(
                "INSERT OR REPLACE INTO kv_store (k, v) VALUES (?, ?)",
                ("runtime_config", json.dumps(data)),
            )
            conn.commit()
    except Exception as err:
        print(f"SQLite save failed: {err}")


def load_runtime_config():
    global runtime_config

    loaded = None
    if _mongo_collection is not None:
        try:
            doc = _mongo_collection.find_one({"_id": "runtime_config"})
            if doc and isinstance(doc.get("data"), dict):
                loaded = doc["data"]
                print("Loaded friend bot config from MongoDB")
        except Exception as mongo_err:
            print(f"MongoDB load failed, falling back to SQLite/JSON: {mongo_err}")

    if loaded is None:
        loaded = _load_from_sqlite()

    if loaded is None and CONFIG_PATH.is_file():
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as cfg_file:
                loaded = json.load(cfg_file)
        except (json.JSONDecodeError, OSError) as load_error:
            print(f"Config load failed, using defaults: {load_error}")
            loaded = {}

    if loaded is None:
        loaded = {}

    merged = json.loads(json.dumps(DEFAULT_RUNTIME_CONFIG))

    for pipeline_key in ("1", "2", "3"):
        env_specific = (
            os.getenv(f"FRIEND_SOURCE_CHANNEL_{pipeline_key}")
            or os.getenv(f"SOURCE_CHANNEL_{pipeline_key}")
        )
        if env_specific:
            merged["source_channels"][pipeline_key] = normalize_channel_id(env_specific)
        elif "source_channels" in loaded and pipeline_key in loaded["source_channels"]:
            merged["source_channels"][pipeline_key] = normalize_channel_id(
                loaded["source_channels"][pipeline_key]
            )
        else:
            merged["source_channels"][pipeline_key] = get_default_source_id(pipeline_key)

        if pipeline_key in loaded.get("channels", {}) and loaded["channels"][pipeline_key]:
            merged["channels"][pipeline_key] = [
                normalize_channel_id(channel_id)
                for channel_id in loaded["channels"][pipeline_key]
            ]
        if pipeline_key in loaded.get("disabled", {}):
            merged["disabled"][pipeline_key] = [
                normalize_channel_id(channel_id)
                for channel_id in loaded["disabled"][pipeline_key]
            ]
        if pipeline_key in loaded.get("interval_minutes", {}):
            merged["interval_minutes"][pipeline_key] = int(
                loaded["interval_minutes"][pipeline_key]
            )
        if pipeline_key in loaded.get("post_qty", {}):
            merged["post_qty"][pipeline_key] = int(loaded["post_qty"][pipeline_key])
        start_ids = loaded.get("start_msg_id", {})
        if pipeline_key in start_ids and start_ids[pipeline_key] is not None:
            merged["start_msg_id"][pipeline_key] = int(start_ids[pipeline_key])
        curr_ids = loaded.get("current_msg_id", {})
        if pipeline_key in curr_ids and curr_ids[pipeline_key] is not None:
            merged["current_msg_id"][pipeline_key] = int(curr_ids[pipeline_key])
        last_ids = loaded.get("last_posted_id", {})
        if pipeline_key in last_ids and last_ids[pipeline_key] is not None:
            merged["last_posted_id"][pipeline_key] = int(last_ids[pipeline_key])
        running_map = loaded.get("is_running", {})
        if pipeline_key in running_map:
            merged["is_running"][pipeline_key] = bool(running_map[pipeline_key])

    if isinstance(loaded.get("channel_titles"), dict):
        merged["channel_titles"] = {
            str(channel_id): str(title)
            for channel_id, title in loaded["channel_titles"].items()
        }

    runtime_config = merged
    sync_globals_from_config()
    save_runtime_config()


def save_runtime_config():
    if _mongo_collection is not None:
        try:
            _mongo_collection.update_one(
                {"_id": "runtime_config"},
                {"$set": {"data": runtime_config}},
                upsert=True,
            )
        except Exception as mongo_err:
            print(f"MongoDB save failed: {mongo_err}")

    _save_to_sqlite(runtime_config)

    try:
        with open(CONFIG_PATH, "w", encoding="utf-8") as cfg_file:
            json.dump(runtime_config, cfg_file, indent=2)
    except OSError as save_error:
        print(f"Config save failed: {save_error}")


def sync_globals_from_config():
    global CHILD_CHANNEL_IDS, CHILD_CHANNEL_IDS_2, CHILD_CHANNEL_IDS_3
    global INTERVAL_MINUTES, INTERVAL_MINUTES_2, INTERVAL_MINUTES_3
    global POST_QTY, POST_QTY_2, POST_QTY_3
    global START_FROM_MSG_ID, START_FROM_MSG_ID_2, START_FROM_MSG_ID_3

    if not runtime_config:
        return

    CHILD_CHANNEL_IDS = list(runtime_config["channels"]["1"])
    CHILD_CHANNEL_IDS_2 = list(runtime_config["channels"]["2"])
    CHILD_CHANNEL_IDS_3 = list(runtime_config["channels"]["3"])

    INTERVAL_MINUTES = runtime_config["interval_minutes"]["1"]
    INTERVAL_MINUTES_2 = runtime_config["interval_minutes"]["2"]
    INTERVAL_MINUTES_3 = runtime_config["interval_minutes"]["3"]

    POST_QTY = runtime_config["post_qty"]["1"]
    POST_QTY_2 = runtime_config["post_qty"]["2"]
    POST_QTY_3 = runtime_config["post_qty"]["3"]

    start_ids = runtime_config.setdefault("start_msg_id", {"1": None, "2": None, "3": None})
    curr_ids = runtime_config.setdefault("current_msg_id", {"1": None, "2": None, "3": None})

    if not pipeline_is_running("1"):
        START_FROM_MSG_ID = curr_ids.get("1") if curr_ids.get("1") is not None else start_ids.get("1")
    if not pipeline_is_running("2"):
        START_FROM_MSG_ID_2 = curr_ids.get("2") if curr_ids.get("2") is not None else start_ids.get("2")
    if not pipeline_is_running("3"):
        START_FROM_MSG_ID_3 = curr_ids.get("3") if curr_ids.get("3") is not None else start_ids.get("3")


def get_pipeline_source_id(pipeline_key):
    pipeline_key = str(pipeline_key)
    sources = runtime_config.setdefault("source_channels", {})
    if pipeline_key in sources and sources[pipeline_key]:
        return sources[pipeline_key]
    return get_default_source_id(pipeline_key)


def set_pipeline_source_id(pipeline_key, source_id):
    pipeline_key = str(pipeline_key)
    source_id = normalize_channel_id(source_id)
    runtime_config.setdefault("source_channels", {})[pipeline_key] = source_id
    save_runtime_config()


def set_pipeline_start_id(pipeline_key, message_id):
    pipeline_key = str(pipeline_key)
    message_id = int(message_id)
    runtime_config.setdefault("start_msg_id", {"1": None, "2": None, "3": None})[
        pipeline_key
    ] = message_id
    runtime_config.setdefault("current_msg_id", {"1": None, "2": None, "3": None})[
        pipeline_key
    ] = message_id
    runtime_config.setdefault("last_posted_id", {"1": None, "2": None, "3": None})[
        pipeline_key
    ] = None
    save_runtime_config()

    var_map = {
        "1": "START_FROM_MSG_ID",
        "2": "START_FROM_MSG_ID_2",
        "3": "START_FROM_MSG_ID_3",
    }
    globals()[var_map[pipeline_key]] = message_id


def get_pipeline_start_id(pipeline_key):
    start_ids = runtime_config.get("start_msg_id", {})
    return start_ids.get(str(pipeline_key))


def save_pipeline_progress(pipeline_key, current_id, last_posted_id=None):
    pipeline_key = str(pipeline_key)
    runtime_config.setdefault("current_msg_id", {"1": None, "2": None, "3": None})[
        pipeline_key
    ] = int(current_id)
    if last_posted_id is not None:
        runtime_config.setdefault("last_posted_id", {"1": None, "2": None, "3": None})[
            pipeline_key
        ] = int(last_posted_id)
    save_runtime_config()


def set_pipeline_last_posted_id(pipeline_key, message_id):
    pipeline_key = str(pipeline_key)
    runtime_config.setdefault("last_posted_id", {"1": None, "2": None, "3": None})[
        pipeline_key
    ] = int(message_id)
    save_runtime_config()


def get_pipeline_last_posted_id(pipeline_key):
    last_ids = runtime_config.get("last_posted_id", {})
    return last_ids.get(str(pipeline_key))


def get_pipeline_current_msg_id(pipeline_key):
    pipeline_key = str(pipeline_key)
    var_map = {
        "1": "START_FROM_MSG_ID",
        "2": "START_FROM_MSG_ID_2",
        "3": "START_FROM_MSG_ID_3",
    }
    var_name = var_map.get(pipeline_key)
    live_val = globals().get(var_name) if var_name else None
    if live_val is not None:
        return live_val
    curr_ids = runtime_config.get("current_msg_id", {})
    if curr_ids.get(pipeline_key) is not None:
        return curr_ids[pipeline_key]
    return get_pipeline_start_id(pipeline_key)


def pipeline_is_running(pipeline_key):
    running_map = {"1": "IS_RUNNING", "2": "IS_RUNNING_2", "3": "IS_RUNNING_3"}
    return bool(globals()[running_map[pipeline_key]])


def stop_pipeline(pipeline_key):
    pipeline_key = str(pipeline_key)
    running_map = {"1": "IS_RUNNING", "2": "IS_RUNNING_2", "3": "IS_RUNNING_3"}
    globals()[running_map[pipeline_key]] = False
    runtime_config.setdefault("is_running", {"1": False, "2": False, "3": False})[
        pipeline_key
    ] = False
    save_runtime_config()
    task = PIPELINE_TASKS.get(pipeline_key)
    if task and not task.done():
        task.cancel()
    PIPELINE_TASKS[pipeline_key] = None


def is_admin(user_id):
    return user_id in ADMIN_USER_IDS


def pipeline_channels(pipeline_key):
    return list(runtime_config["channels"][pipeline_key])


def pipeline_disabled_set(pipeline_key):
    return set(int(channel_id) for channel_id in runtime_config["disabled"][pipeline_key])


def pipeline_active_channels(pipeline_key):
    disabled = pipeline_disabled_set(pipeline_key)
    return [ch for ch in pipeline_channels(pipeline_key) if ch not in disabled]


def set_pipeline_interval(pipeline_key, minutes):
    runtime_config["interval_minutes"][pipeline_key] = int(minutes)
    save_runtime_config()
    sync_globals_from_config()


def set_pipeline_post_qty(pipeline_key, qty):
    runtime_config["post_qty"][pipeline_key] = max(1, int(qty))
    save_runtime_config()
    sync_globals_from_config()


def toggle_pipeline_channel(pipeline_key, channel_id):
    channel_id = normalize_channel_id(channel_id)
    channels = runtime_config["channels"][pipeline_key]
    if channel_id not in channels:
        return False, "Channel not in list"

    disabled = runtime_config["disabled"][pipeline_key]
    if channel_id in disabled:
        disabled.remove(channel_id)
        enabled = True
    else:
        disabled.append(channel_id)
        enabled = False

    save_runtime_config()
    state = "enabled ✅" if enabled else "disabled ❌"
    return True, f"`{channel_id}` {state}"


def add_pipeline_channel(pipeline_key, channel_id):
    channel_id = normalize_channel_id(channel_id)
    channels = runtime_config["channels"][pipeline_key]
    if channel_id in channels:
        return False, "Already in list"
    channels.append(channel_id)
    disabled = runtime_config["disabled"][pipeline_key]
    if channel_id in disabled:
        disabled.remove(channel_id)
    save_runtime_config()
    sync_globals_from_config()
    return True, f"Added `{channel_id}`"


def remove_pipeline_channel(pipeline_key, channel_id):
    channel_id = normalize_channel_id(channel_id)
    channels = runtime_config["channels"][pipeline_key]
    if channel_id not in channels:
        return False, "Not in list"
    channels.remove(channel_id)
    disabled = runtime_config["disabled"][pipeline_key]
    if channel_id in disabled:
        disabled.remove(channel_id)
    save_runtime_config()
    sync_globals_from_config()
    return True, f"Removed `{channel_id}`"


async def notify_source_id_exhausted(
    running_flag_name, start_var_name, miss_streak, source_channel_id
):
    current_msg_id = globals()[start_var_name]
    pipeline_key = "1" if running_flag_name == "IS_RUNNING" else ("2" if "2" in running_flag_name else "3")
    last_posted = get_pipeline_last_posted_id(pipeline_key)
    last_posted_line = f"\nLast posted msg id: `{last_posted}`" if last_posted is not None else ""
    await report_issue(
        f"🛑 `{running_flag_name}` auto-stopped\n"
        f"No message at `{miss_streak}` ids in a row (from `{current_msg_id - miss_streak}`)."
        f"{last_posted_line}\n"
        f"Source: `{source_channel_id}`\n"
        f"Likely past last post — set a new start id or use /stopbot."
    )
    globals()[running_flag_name] = False
    runtime_config.setdefault("is_running", {"1": False, "2": False, "3": False})[
        pipeline_key
    ] = False
    save_runtime_config()


CHANNEL_POST_FAILURES = (
    PeerIdInvalidError,
    ChannelPrivateError,
    ChatWriteForbiddenError,
    ChatRestrictedError,
    UserBannedInChannelError,
)

# ---------------- DELIVER POST ----------------

async def deliver_post_to_channel(target, msg):
    """
    Send the exact post from the source channel to child channel.
    Preserves original media and formatting entities.
    NO footers and NO buttons are added.
    """
    # 1. Media handling (Photos, Videos, Documents, Audio, Animations)
    if isinstance(msg.media, (MessageMediaPhoto, MessageMediaDocument)):
        try:
            await bot.send_file(
                target,
                msg.media,
                caption=msg.message or "",
                formatting_entities=msg.entities,
            )
            return
        except ChatRestrictedError:
            print(f"Media restricted in {target}, sending text-only")
        except Exception as e:
            err_str = str(e).upper()
            if "MEDIA_CAPTION_TOO_LONG" in err_str:
                # If caption exceeds 1024 characters, send media then caption separately
                await bot.send_file(target, msg.media)
                if msg.message:
                    await bot.send_message(
                        target,
                        msg.message,
                        formatting_entities=msg.entities,
                        link_preview=True,
                    )
                return
            print(f"send_file failed ({e}), attempting text-only fallback: {e}")

    # 2. Text message handling (or fallback if media failed/restricted)
    if msg.message:
        await bot.send_message(
            target,
            msg.message,
            formatting_entities=msg.entities,
            link_preview=True,
        )


async def mark_posting_channel_failed(
    pipeline_key, target, running_flag_name, disabled_channels, error
):
    disabled_channels.add(target)
    channel_id = int(target)
    config_disabled = runtime_config["disabled"][pipeline_key]
    if channel_id not in config_disabled:
        config_disabled.append(channel_id)
        save_runtime_config()

    await report_issue(
        f"❌ Skipping channel `{target}` for `{running_flag_name}`\n"
        f"{type(error).__name__}: {error}\n"
        f"Turned off in /admin (✅ to re-enable when fixed)."
    )
    print(f"Skipped {target}: {error}")


def admin_pipeline_title(pipeline_key):
    titles = {
        "1": "📦 Set 1",
        "2": "📦 Set 2",
        "3": "📦 Set 3",
    }
    return titles.get(str(pipeline_key), f"Set {pipeline_key}")


async def build_admin_main_text():
    lines = [
        "**👑 Admin Panel — Channel Sets**",
        "",
        "Select a set to manage channels, start ID, interval, or source library:",
        "",
    ]
    for pk in ("1", "2", "3"):
        src_id = get_pipeline_source_id(pk)
        src_title = await fetch_channel_title(src_id)
        active = len(pipeline_active_channels(pk))
        total = len(pipeline_channels(pk))
        status = "🟢 Running" if pipeline_is_running(pk) else "⚪ Stopped"
        lines.append(
            f"**📦 Set {pk}** [{status}]\n"
            f"• Source Library: `{src_id}` (**{src_title}**)\n"
            f"• Target Channels: `{active}/{total}` active\n"
        )
    lines.append("Tap a button below to configure that set:")
    return "\n".join(lines)


def build_admin_main_buttons():
    return [
        [
            Button.inline("📦 Set 1", b"adm:p1"),
            Button.inline("📦 Set 2", b"adm:p2"),
            Button.inline("📦 Set 3", b"adm:p3"),
        ],
        [
            Button.inline("🔄 Refresh Status", b"adm:home"),
        ]
    ]


def shorten_button_text(text, max_len=30):
    cleaned = re.sub(r"\s+", " ", (text or "").strip())
    if len(cleaned) <= max_len:
        return cleaned
    return cleaned[: max_len - 1] + "…"


def format_channel_button_label(mark, channel_id, channel_name, max_len=64):
    channel_id = int(channel_id)
    id_part = f"{mark} {channel_id} "
    full = id_part + channel_name
    if len(full) <= max_len:
        return full

    room_for_name = max_len - len(id_part)
    if room_for_name < 4:
        return shorten_button_text(f"{mark} {channel_id}", max_len=max_len)
    short_name = channel_name[: room_for_name - 1] + "…"
    return id_part + short_name


def format_channel_line(mark, channel_id, channel_name):
    return f"{mark} `{channel_id}` **{channel_name}**"


async def fetch_channel_title(channel_id, refresh=False):
    channel_id = int(channel_id)
    key = str(channel_id)
    titles = runtime_config.setdefault("channel_titles", {})

    if not refresh and titles.get(key):
        return titles[key]

    try:
        entity = await bot.get_entity(channel_id)
        title = getattr(entity, "title", None)
        if not title:
            username = getattr(entity, "username", None)
            if username:
                title = f"@{username}"
            else:
                first = getattr(entity, "first_name", None) or ""
                last = getattr(entity, "last_name", None) or ""
                title = f"{first} {last}".strip() or key
        titles[key] = title
        save_runtime_config()
        return title
    except Exception as fetch_error:
        print(f"Channel title lookup failed for {channel_id}: {fetch_error}")
        fallback = titles.get(key) or f"Channel {key[-6:]}"
        return fallback


async def build_admin_pipeline_buttons(pipeline_key):
    pk = pipeline_key
    interval = runtime_config["interval_minutes"][pk]
    qty = runtime_config["post_qty"][pk]
    rows = [
        [
            Button.inline(
                "⏹ Stop" if pipeline_is_running(pk) else "▶ Run",
                f"adm:{'stop' if pipeline_is_running(pk) else 'run'}:{pk}".encode(),
            ),
            Button.inline("✏ Start ID", f"adm:set:{pk}".encode()),
            Button.inline("✏ Source ID", f"adm:src:{pk}".encode()),
        ],
        [
            Button.inline(f"⏱ {interval}m ✓", f"adm:i{pk}:{interval}".encode()),
        ],
        [
            Button.inline("15m", f"adm:i{pk}:15".encode()),
            Button.inline("30m", f"adm:i{pk}:30".encode()),
            Button.inline("45m", f"adm:i{pk}:45".encode()),
            Button.inline("60m", f"adm:i{pk}:60".encode()),
        ],
        [
            Button.inline("120m", f"adm:i{pk}:120".encode()),
            Button.inline("150m", f"adm:i{pk}:150".encode()),
        ],
        [
            Button.inline(f"📦 qty {qty} ✓", f"adm:q{pk}:{qty}".encode()),
        ],
        [
            Button.inline("1", f"adm:q{pk}:1".encode()),
            Button.inline("2", f"adm:q{pk}:2".encode()),
            Button.inline("3", f"adm:q{pk}:3".encode()),
            Button.inline("5", f"adm:q{pk}:5".encode()),
        ],
    ]

    disabled = pipeline_disabled_set(pk)
    for idx, channel_id in enumerate(pipeline_channels(pk)):
        mark = "✅" if channel_id not in disabled else "❌"
        channel_name = await fetch_channel_title(channel_id)
        label = format_channel_button_label(mark, channel_id, channel_name)
        rows.append(
            [
                Button.inline(label, f"adm:t{pk}:{idx}".encode()),
                Button.inline("🗑", f"adm:r{pk}:{idx}".encode()),
            ]
        )

    rows.append([Button.inline("➕ Add channel", f"adm:a{pk}".encode())])
    rows.append([
        Button.inline("🔄 Refresh", f"adm:p{pk}".encode()),
        Button.inline("« Back", b"adm:home"),
    ])
    return rows


async def admin_pipeline_text(pipeline_key):
    pk = str(pipeline_key)
    start_id = get_pipeline_start_id(pk)
    last_posted_id = get_pipeline_last_posted_id(pk)
    current_scan_id = get_pipeline_current_msg_id(pk)
    running_label = "🟢 Running" if pipeline_is_running(pk) else "⚪ Stopped"
    source_id = get_pipeline_source_id(pk)
    src_title = await fetch_channel_title(source_id)

    lines = [
        f"**{admin_pipeline_title(pk)}**",
        "",
        f"Status: {running_label}",
        f"Source channel: `{source_id}` (**{src_title}**)",
        f"Start msg id: `{start_id if start_id is not None else 'not set'}`",
        f"Current msg id: `{current_scan_id if current_scan_id is not None else 'not set'}`",
        f"Last posted id: `{last_posted_id if last_posted_id is not None else 'None yet'}`",
    ]

    src_latest = await get_source_latest_message_id(source_id)
    if src_latest is not None:
        lines.append(f"Source latest id: `{src_latest}`")
        ref_id = current_scan_id if current_scan_id is not None else (last_posted_id or start_id)
        if ref_id is not None:
            rem = max(0, src_latest - ref_id + 1)
            lines.append(f"Remaining in source: `~{rem}`")

    lines.extend(
        [
            f"Interval: `{runtime_config['interval_minutes'][pk]}` min",
            f"Post qty: `{runtime_config['post_qty'][pk]}`",
            "",
            "**Channels:**",
        ]
    )

    disabled = pipeline_disabled_set(pk)
    channels = pipeline_channels(pk)
    if not channels:
        lines.append("_(No channels added yet)_")
    else:
        for channel_id in channels:
            mark = "✅" if channel_id not in disabled else "❌"
            channel_name = await fetch_channel_title(channel_id)
            lines.append(format_channel_line(mark, channel_id, channel_name))

    lines.extend(
        [
            "",
            "Tap ✅/❌ on a channel name to enable/disable posting.",
            "🗑 removes channel from this set.",
            "",
            f"Commands: `/startfrom {start_id or 1}`, `/interval {runtime_config['interval_minutes'][pk]}`, `/postqty {runtime_config['post_qty'][pk]}`, `/setsource <id>`, `/addch <id>`",
        ]
    )
    return "\n".join(lines)


load_runtime_config()


def build_run_pipeline_kwargs(pipeline_key):
    pk = str(pipeline_key)
    return {
        "pipeline_key": pk,
        "source_channel_id": get_pipeline_source_id(pk),
        "start_var_name": "START_FROM_MSG_ID" if pk == "1" else f"START_FROM_MSG_ID_{pk}",
        "interval_var_name": "INTERVAL_MINUTES" if pk == "1" else f"INTERVAL_MINUTES_{pk}",
        "post_qty_var_name": "POST_QTY" if pk == "1" else f"POST_QTY_{pk}",
        "running_flag_name": "IS_RUNNING" if pk == "1" else f"IS_RUNNING_{pk}",
    }


async def launch_pipeline(pipeline_key):
    pipeline_key = str(pipeline_key)
    if pipeline_key not in ("1", "2", "3"):
        return False, "Invalid set"

    kwargs = build_run_pipeline_kwargs(pipeline_key)
    running_var = kwargs["running_flag_name"]
    start_var = kwargs["start_var_name"]

    existing_task = PIPELINE_TASKS.get(pipeline_key)
    if existing_task and not existing_task.done() and globals()[running_var]:
        return False, "Already running"

    if existing_task and not existing_task.done():
        existing_task.cancel()
        try:
            await existing_task
        except (asyncio.CancelledError, Exception):
            pass

    if globals()[start_var] is None:
        return False, "Set start message id first (e.g. /startfrom 1)"

    if not pipeline_active_channels(pipeline_key):
        return False, "No active channels in this set"

    globals()[running_var] = True
    runtime_config.setdefault("is_running", {"1": False, "2": False, "3": False})[
        pipeline_key
    ] = True
    save_runtime_config()
    PIPELINE_TASKS[pipeline_key] = asyncio.create_task(run_pipeline(**kwargs))
    return True, f"Set {pipeline_key} started 🚀"


# ---------------- REPORT ----------------

async def report_issue(issue_text):
    for uid in ADMIN_USER_IDS:
        try:
            await bot.send_message(uid, issue_text)
        except Exception as report_error:
            print(f"Failed to send issue log to {uid}: {report_error}")


# ---------------- COMMANDS ----------------

@bot.on(events.NewMessage(pattern=r"^/start"))
async def start(event):
    if is_admin(event.sender_id):
        await event.respond(
            "👋 **Hello Admin!**\n\n"
            "This bot forwards posts from your source channel to your target channels.\n"
            "• Exact source post sent\n"
            "• No footer added\n"
            "• No inline buttons added\n\n"
            "Use /admin to open the admin panel or /help for all commands.",
            buttons=[[Button.inline("⚙ Open Admin Panel", b"adm:p1")]],
            parse_mode="md",
        )
    else:
        await event.respond("Bot is active and running.")


@bot.on(events.NewMessage(pattern=r"^/backup$"))
async def backup_cmd(event):
    if not is_admin(event.sender_id):
        return
    save_runtime_config()
    await event.respond(
        "💾 **Backup Config** — reply `/restore` to this file anytime to restore all sets, channels & IDs.",
        file=str(CONFIG_PATH),
        parse_mode="md",
    )


@bot.on(events.NewMessage(pattern=r"^/restore$"))
async def restore_cmd(event):
    if not is_admin(event.sender_id):
        return
    reply = await event.get_reply_message()
    if not reply:
        await event.respond("Reply `/restore` to a `/backup` JSON file.")
        return

    try:
        if reply.document:
            raw_bytes = await reply.download_media(bytes)
            loaded = json.loads(raw_bytes.decode("utf-8"))
        elif reply.text:
            loaded = json.loads(reply.text)
        else:
            await event.respond("No JSON config found in replied message.")
            return

        if _mongo_collection is not None:
            try:
                _mongo_collection.update_one(
                    {"_id": "runtime_config"},
                    {"$set": {"data": loaded}},
                    upsert=True,
                )
            except Exception as mongo_err:
                print(f"MongoDB restore save failed: {mongo_err}")
        _save_to_sqlite(loaded)
        with open(CONFIG_PATH, "w", encoding="utf-8") as cfg_file:
            json.dump(loaded, cfg_file, indent=2)
        load_runtime_config()
        await event.respond("✅ Config restored from backup! Use /status or /admin to verify.")
    except Exception as restore_err:
        await event.respond(f"❌ Restore failed: {restore_err}")


@bot.on(events.NewMessage(pattern=r"^/help$"))
async def help_cmd(event):
    if not is_admin(event.sender_id):
        return

    help_text = """**📋 Available Commands:**

`/admin` - Open the visual admin control panel
`/status` - Check current bot status & all sets overview

**Pipeline Controls:**
`/run` or `/run1`, `/run2`, `/run3` - Start forwarding for Set 1 / 2 / 3
`/stopbot` or `/stop` (or `/stop2`, `/stop3`) - Stop Set 1 / 2 / 3

**Source Library Customization:**
`/setsource` - View current source library channels for all sets
`/setsource <1|2|3> <channel_id>` - Set source channel for a specific set
  _Example:_ `/setsource 2 -1003109840917`

**Settings (append 2 or 3 for other sets):**
`/startfrom <id>` - Set start message ID (e.g. `/startfrom 100`, `/startfrom2 50`)
`/interval <minutes>` - Set posting interval in mins (e.g. `/interval 30`, `/interval2 45`)
`/postqty <qty>` - Set number of posts per interval (e.g. `/postqty 1`, `/postqty2 2`)

**Channel Management:**
`/addch <id>` - Add target channel to Set 1 (`/addch2`, `/addch3`)
`/removech <id>` - Remove target channel from Set 1 (`/removech2`, `/removech3`)
"""
    await event.respond(help_text, parse_mode="md")


@bot.on(events.NewMessage(pattern=r"^/status(?:[_\s]*([123]))?$"))
async def status_cmd(event):
    if not is_admin(event.sender_id):
        return
    pk = event.pattern_match.group(1)
    if pk in ("1", "2", "3"):
        await event.respond(
            await admin_pipeline_text(pk),
            buttons=await build_admin_pipeline_buttons(pk),
            parse_mode="md",
        )
    else:
        await event.respond(
            await build_admin_main_text(),
            buttons=build_admin_main_buttons(),
            parse_mode="md",
        )


@bot.on(events.NewMessage(pattern=r"^/admin$"))
async def admin_menu(event):
    if not is_admin(event.sender_id):
        return

    await event.respond(
        await build_admin_main_text(),
        buttons=build_admin_main_buttons(),
        parse_mode="md",
    )


# ---------------- CALLBACK QUERIES ----------------

@bot.on(events.CallbackQuery)
async def admin_callback(event):
    if not is_admin(event.sender_id):
        await event.answer("Not allowed.", alert=True)
        return

    data = event.data.decode("utf-8")
    parts = data.split(":")

    if len(parts) < 2 or parts[0] != "adm":
        return

    action = parts[1]

    if action == "home":
        await event.edit(
            await build_admin_main_text(),
            buttons=build_admin_main_buttons(),
            parse_mode="md",
        )
        await event.answer()
        return

    if action.startswith("p") and len(action) == 2 and action[1] in "123":
        pipeline_key = action[1]
        await event.edit(
            await admin_pipeline_text(pipeline_key),
            buttons=await build_admin_pipeline_buttons(pipeline_key),
            parse_mode="md",
        )
        await event.answer()
        return

    if action.startswith("i") and len(parts) == 3:
        pipeline_key = action[1]
        minutes = int(parts[2])
        set_pipeline_interval(pipeline_key, minutes)
        await event.edit(
            await admin_pipeline_text(pipeline_key),
            buttons=await build_admin_pipeline_buttons(pipeline_key),
            parse_mode="md",
        )
        await event.answer(f"Interval → {minutes} min")
        return

    if action.startswith("q") and len(parts) == 3:
        pipeline_key = action[1]
        qty = int(parts[2])
        set_pipeline_post_qty(pipeline_key, qty)
        await event.edit(
            await admin_pipeline_text(pipeline_key),
            buttons=await build_admin_pipeline_buttons(pipeline_key),
            parse_mode="md",
        )
        await event.answer(f"Post qty → {qty}")
        return

    if action == "run" and len(parts) == 3:
        pipeline_key = parts[2]
        ok, msg = await launch_pipeline(pipeline_key)
        await event.edit(
            await admin_pipeline_text(pipeline_key),
            buttons=await build_admin_pipeline_buttons(pipeline_key),
            parse_mode="md",
        )
        await event.answer(msg[:200], alert=not ok)
        return

    if action == "stop" and len(parts) == 3:
        pipeline_key = parts[2]
        stop_pipeline(pipeline_key)
        await event.edit(
            await admin_pipeline_text(pipeline_key),
            buttons=await build_admin_pipeline_buttons(pipeline_key),
            parse_mode="md",
        )
        await event.answer(f"Set {pipeline_key} stopped 🛑")
        return

    if action == "set" and len(parts) == 3:
        pipeline_key = parts[2]
        pending_admin_action[event.sender_id] = {
            "action": "set_start_id",
            "pipeline": pipeline_key,
        }
        current = get_pipeline_start_id(pipeline_key)
        hint = f" current: {current}" if current is not None else ""
        await event.answer(
            f"Send start message id (number).{hint}",
            alert=True,
        )
        return

    if action == "src" and len(parts) == 3:
        pipeline_key = parts[2]
        pending_admin_action[event.sender_id] = {
            "action": "set_source_id",
            "pipeline": pipeline_key,
        }
        current = get_pipeline_source_id(pipeline_key)
        hint = f" (Current: `{current}`)" if current is not None else ""
        await event.respond(
            f"✏️ **Set {pipeline_key} — Configure Source Library Channel**\n\n"
            f"Send the Telegram channel ID for **Set {pipeline_key}** source library in this chat.{hint}\n\n"
            f"• Example: `-1003109840917` or `1003109840917`\n"
            f"• *Make sure this bot is added as an **Admin** in the source channel.*",
            parse_mode="md",
        )
        await event.answer(f"Send source ID for Set {pipeline_key}", alert=False)
        return

    if action.startswith("t") and len(parts) == 3:
        pipeline_key = action[1]
        idx = int(parts[2])
        channels = pipeline_channels(pipeline_key)
        if idx < 0 or idx >= len(channels):
            await event.answer("Channel not found.", alert=True)
            return
        ok, _ = toggle_pipeline_channel(pipeline_key, channels[idx])
        channel_name = await fetch_channel_title(channels[idx])
        if ok:
            if channels[idx] in pipeline_disabled_set(pipeline_key):
                msg = f"{channel_name}: posting off ❌"
            else:
                msg = f"{channel_name}: posting on ✅"
        else:
            msg = "Channel not in list"
        await event.edit(
            await admin_pipeline_text(pipeline_key),
            buttons=await build_admin_pipeline_buttons(pipeline_key),
            parse_mode="md",
        )
        await event.answer(msg[:200], alert=not ok)
        return

    if action.startswith("r") and len(parts) == 3:
        pipeline_key = action[1]
        idx = int(parts[2])
        channels = pipeline_channels(pipeline_key)
        if idx < 0 or idx >= len(channels):
            await event.answer("Channel not found.", alert=True)
            return
        channel_name = await fetch_channel_title(channels[idx])
        ok, msg = remove_pipeline_channel(pipeline_key, channels[idx])
        if ok:
            msg = f"Removed {channel_name}"
        await event.edit(
            await admin_pipeline_text(pipeline_key),
            buttons=await build_admin_pipeline_buttons(pipeline_key),
            parse_mode="md",
        )
        await event.answer(msg[:200], alert=not ok)
        return

    if action.startswith("a") and len(action) == 2 and action[1] in "123":
        pipeline_key = action[1]
        pending_admin_action[event.sender_id] = {
            "action": "add_channel",
            "pipeline": pipeline_key,
        }
        await event.answer("Send channel id (e.g. -1001234567890 or 1001234567890)", alert=True)
        return


# ---------------- PENDING INPUT HANDLER ----------------

@bot.on(events.NewMessage)
async def admin_pending_input(event):
    if not is_admin(event.sender_id):
        return

    pending = pending_admin_action.get(event.sender_id)
    if not pending:
        return

    text = (event.raw_text or "").strip()
    if text.startswith("/"):
        return

    match = re.match(r"^-?\d+$", text)
    if not match:
        return

    if pending.get("action") == "add_channel":
        pipeline_key = pending["pipeline"]
        del pending_admin_action[event.sender_id]

        channel_id = normalize_channel_id(text)
        ok, msg = add_pipeline_channel(pipeline_key, channel_id)
        if ok:
            channel_name = await fetch_channel_title(channel_id, refresh=True)
            msg = f"Added **{channel_name}** (`{channel_id}`)"
        await event.respond(
            msg,
            buttons=await build_admin_pipeline_buttons(pipeline_key),
            parse_mode="md",
        )
        return

    if pending.get("action") == "set_start_id":
        pipeline_key = pending["pipeline"]
        del pending_admin_action[event.sender_id]
        set_pipeline_start_id(pipeline_key, int(text))
        await event.respond(
            f"Set {pipeline_key} start msg id = `{int(text)}`",
            buttons=await build_admin_pipeline_buttons(pipeline_key),
            parse_mode="md",
        )
        return

    if pending.get("action") == "set_source_id":
        pipeline_key = pending["pipeline"]
        del pending_admin_action[event.sender_id]
        src_id = normalize_channel_id(text)
        set_pipeline_source_id(pipeline_key, src_id)
        src_title = await fetch_channel_title(src_id, refresh=True)
        await event.respond(
            f"✅ **Set {pipeline_key} Source Library Updated!**\n\n"
            f"• Source ID: `{src_id}`\n"
            f"• Channel Name: **{src_title}**\n\n"
            f"⚠️ *Ensure this bot is added as **Admin** in `{src_id}`!*\n"
            f"💡 *Remember to update Start Msg ID if needed via `[ ✏ Start ID ]` or `/startfrom{pipeline_key} <id>`.*",
            buttons=await build_admin_pipeline_buttons(pipeline_key),
            parse_mode="md",
        )
        return


# =========================================================
# ================= PIPELINE 1 COMMANDS ===================
# =========================================================

@bot.on(events.NewMessage(pattern=r"^/startfrom(?:1)?(?:_|\s+)(\d+)$"))
async def startfrom(event):
    if not is_admin(event.sender_id):
        return
    msg_id = int(event.pattern_match.group(1))
    set_pipeline_start_id("1", msg_id)
    await event.respond(f"✅ Set 1 Start ID = `{msg_id}`", parse_mode="md")


@bot.on(events.NewMessage(pattern=r"^/interval(?:1)?(?:_|\s+)(\d+)$"))
async def interval(event):
    if not is_admin(event.sender_id):
        return
    mins = int(event.pattern_match.group(1))
    set_pipeline_interval("1", mins)
    await event.respond(f"⏱ Set 1 Interval = `{mins}` mins", parse_mode="md")


@bot.on(events.NewMessage(pattern=r"^/postqty(?:1)?(?:_|\s+)(\d+)$"))
async def postqty(event):
    if not is_admin(event.sender_id):
        return
    qty = int(event.pattern_match.group(1))
    set_pipeline_post_qty("1", qty)
    await event.respond(f"📦 Set 1 Qty = `{qty}`", parse_mode="md")


@bot.on(events.NewMessage(pattern=r"^/setsource(?:[_\s]*([123]))?(?:[_\s]+)(-?\d+)$"))
async def set_source_cmd(event):
    if not is_admin(event.sender_id):
        return
    pk = event.pattern_match.group(1) or "1"
    raw_cid = event.pattern_match.group(2)
    src_id = normalize_channel_id(raw_cid)
    set_pipeline_source_id(pk, src_id)
    src_title = await fetch_channel_title(src_id, refresh=True)
    await event.respond(
        f"✅ **Set {pk} Source Library Updated!**\n\n"
        f"• Source ID: `{src_id}`\n"
        f"• Channel Name: **{src_title}**\n\n"
        f"⚠️ *Make sure bot is added as **Admin** in `{src_id}`!*\n"
        f"💡 *Remember to update Start Msg ID if needed:* `/startfrom{pk} <id>`",
        buttons=await build_admin_pipeline_buttons(pk),
        parse_mode="md",
    )


@bot.on(events.NewMessage(pattern=r"^/setsource(?:[_\s]*([123]))?\s*$"))
async def set_source_help_cmd(event):
    if not is_admin(event.sender_id):
        return
    pk = event.pattern_match.group(1)
    if pk in ("1", "2", "3"):
        current = get_pipeline_source_id(pk)
        title = await fetch_channel_title(current)
        await event.respond(
            f"ℹ️ **Set {pk} Source Channel:**\n`{current}` (**{title}**)\n\n"
            f"To change it, send:\n`/setsource {pk} <channel_id>`\n"
            f"Example: `/setsource {pk} -1003109840917`",
            parse_mode="md",
        )
    else:
        s1 = get_pipeline_source_id("1")
        t1 = await fetch_channel_title(s1)
        s2 = get_pipeline_source_id("2")
        t2 = await fetch_channel_title(s2)
        s3 = get_pipeline_source_id("3")
        t3 = await fetch_channel_title(s3)
        await event.respond(
            f"📖 **Current Source Channels:**\n\n"
            f"• **Set 1:** `{s1}` (**{t1}**)\n"
            f"• **Set 2:** `{s2}` (**{t2}**)\n"
            f"• **Set 3:** `{s3}` (**{t3}**)\n\n"
            f"**To change a source channel:**\n"
            f"`/setsource 1 <id>` — Change Set 1 source\n"
            f"`/setsource 2 <id>` — Change Set 2 source\n"
            f"`/setsource 3 <id>` — Change Set 3 source\n\n"
            f"Or tap **[ ✏ Source ID ]** in `/admin`!",
            parse_mode="md",
        )


@bot.on(events.NewMessage(pattern=r"^/run(?:1)?$"))
async def run_cmd(event):
    if not is_admin(event.sender_id):
        return
    ok, msg = await launch_pipeline("1")
    await event.respond(msg if ok else f"❌ {msg}")


@bot.on(events.NewMessage(pattern=r"^/(?:stopbot|stop)(?:1)?$"))
async def stop_cmd(event):
    if not is_admin(event.sender_id):
        return
    stop_pipeline("1")
    await event.respond("🛑 Set 1 stopped")


@bot.on(events.NewMessage(pattern=r"^/(?:addch|addchannel)(?:1)?(?:_|\s+)(-?\d+)$"))
async def addch1(event):
    if not is_admin(event.sender_id):
        return
    channel_id = normalize_channel_id(event.pattern_match.group(1))
    ok, msg = add_pipeline_channel("1", channel_id)
    if ok:
        title = await fetch_channel_title(channel_id, refresh=True)
        msg = f"Added **{title}** (`{channel_id}`)"
    await event.respond(msg, parse_mode="md")


@bot.on(events.NewMessage(pattern=r"^/(?:removech|removechannel)(?:1)?(?:_|\s+)(-?\d+)$"))
async def removech1(event):
    if not is_admin(event.sender_id):
        return
    channel_id = normalize_channel_id(event.pattern_match.group(1))
    ok, msg = remove_pipeline_channel("1", channel_id)
    await event.respond(msg, parse_mode="md")


# =========================================================
# ================= PIPELINE 2 COMMANDS ===================
# =========================================================

@bot.on(events.NewMessage(pattern=r"^/startfrom2(?:_|\s+)(\d+)$"))
async def startfrom2(event):
    if not is_admin(event.sender_id):
        return
    msg_id = int(event.pattern_match.group(1))
    set_pipeline_start_id("2", msg_id)
    await event.respond(f"✅ Set 2 Start ID = `{msg_id}`", parse_mode="md")


@bot.on(events.NewMessage(pattern=r"^/interval2(?:_|\s+)(\d+)$"))
async def interval2(event):
    if not is_admin(event.sender_id):
        return
    mins = int(event.pattern_match.group(1))
    set_pipeline_interval("2", mins)
    await event.respond(f"⏱ Set 2 Interval = `{mins}` mins", parse_mode="md")


@bot.on(events.NewMessage(pattern=r"^/postqty2(?:_|\s+)(\d+)$"))
async def postqty2(event):
    if not is_admin(event.sender_id):
        return
    qty = int(event.pattern_match.group(1))
    set_pipeline_post_qty("2", qty)
    await event.respond(f"📦 Set 2 Qty = `{qty}`", parse_mode="md")



@bot.on(events.NewMessage(pattern=r"^/run2$"))
async def run2(event):
    if not is_admin(event.sender_id):
        return
    ok, msg = await launch_pipeline("2")
    await event.respond(msg if ok else f"❌ {msg}")


@bot.on(events.NewMessage(pattern=r"^/(?:stopbot_?2|stop2)$"))
async def stopbot2(event):
    if not is_admin(event.sender_id):
        return
    stop_pipeline("2")
    await event.respond("🛑 Set 2 stopped")


@bot.on(events.NewMessage(pattern=r"^/(?:addch2|addchannel2)(?:_|\s+)(-?\d+)$"))
async def addch2(event):
    if not is_admin(event.sender_id):
        return
    channel_id = normalize_channel_id(event.pattern_match.group(1))
    ok, msg = add_pipeline_channel("2", channel_id)
    if ok:
        title = await fetch_channel_title(channel_id, refresh=True)
        msg = f"Added **{title}** (`{channel_id}`)"
    await event.respond(msg, parse_mode="md")


@bot.on(events.NewMessage(pattern=r"^/(?:removech2|removechannel2)(?:_|\s+)(-?\d+)$"))
async def removech2(event):
    if not is_admin(event.sender_id):
        return
    channel_id = normalize_channel_id(event.pattern_match.group(1))
    ok, msg = remove_pipeline_channel("2", channel_id)
    await event.respond(msg, parse_mode="md")


# =========================================================
# ================= PIPELINE 3 COMMANDS ===================
# =========================================================

@bot.on(events.NewMessage(pattern=r"^/startfrom3(?:_|\s+)(\d+)$"))
async def startfrom3(event):
    if not is_admin(event.sender_id):
        return
    msg_id = int(event.pattern_match.group(1))
    set_pipeline_start_id("3", msg_id)
    await event.respond(f"✅ Set 3 Start ID = `{msg_id}`", parse_mode="md")


@bot.on(events.NewMessage(pattern=r"^/interval3(?:_|\s+)(\d+)$"))
async def interval3(event):
    if not is_admin(event.sender_id):
        return
    mins = int(event.pattern_match.group(1))
    set_pipeline_interval("3", mins)
    await event.respond(f"⏱ Set 3 Interval = `{mins}` mins", parse_mode="md")


@bot.on(events.NewMessage(pattern=r"^/postqty3(?:_|\s+)(\d+)$"))
async def postqty3(event):
    if not is_admin(event.sender_id):
        return
    qty = int(event.pattern_match.group(1))
    set_pipeline_post_qty("3", qty)
    await event.respond(f"📦 Set 3 Qty = `{qty}`", parse_mode="md")



@bot.on(events.NewMessage(pattern=r"^/run3$"))
async def run3(event):
    if not is_admin(event.sender_id):
        return
    ok, msg = await launch_pipeline("3")
    await event.respond(msg if ok else f"❌ {msg}")


@bot.on(events.NewMessage(pattern=r"^/(?:stopbot_?3|stop3)$"))
async def stopbot3(event):
    if not is_admin(event.sender_id):
        return
    stop_pipeline("3")
    await event.respond("🛑 Set 3 stopped")


@bot.on(events.NewMessage(pattern=r"^/(?:addch3|addchannel3)(?:_|\s+)(-?\d+)$"))
async def addch3(event):
    if not is_admin(event.sender_id):
        return
    channel_id = normalize_channel_id(event.pattern_match.group(1))
    ok, msg = add_pipeline_channel("3", channel_id)
    if ok:
        title = await fetch_channel_title(channel_id, refresh=True)
        msg = f"Added **{title}** (`{channel_id}`)"
    await event.respond(msg, parse_mode="md")


@bot.on(events.NewMessage(pattern=r"^/(?:removech3|removechannel3)(?:_|\s+)(-?\d+)$"))
async def removech3(event):
    if not is_admin(event.sender_id):
        return
    channel_id = normalize_channel_id(event.pattern_match.group(1))
    ok, msg = remove_pipeline_channel("3", channel_id)
    await event.respond(msg, parse_mode="md")


# =========================================================
# ==================== MAIN PIPELINE ======================
# =========================================================

async def run_pipeline(
    pipeline_key,
    source_channel_id,
    start_var_name,
    interval_var_name,
    post_qty_var_name,
    running_flag_name,
):
    try:
        await _run_pipeline_loop(
            pipeline_key,
            source_channel_id,
            start_var_name,
            interval_var_name,
            post_qty_var_name,
            running_flag_name,
        )
    except asyncio.CancelledError:
        print(f"[{running_flag_name}] Task cancelled cleanly")
        globals()[running_flag_name] = False
    except Exception as pipeline_error:
        print(f"{running_flag_name} crashed: {pipeline_error}")
        await report_issue(
            f"⚠️ `{running_flag_name}` crashed\n"
            f"{type(pipeline_error).__name__}: {pipeline_error}"
        )
        globals()[running_flag_name] = False
        runtime_config.setdefault("is_running", {"1": False, "2": False, "3": False})[
            str(pipeline_key)
        ] = False
        save_runtime_config()


async def _run_pipeline_loop(
    pipeline_key,
    source_channel_id,
    start_var_name,
    interval_var_name,
    post_qty_var_name,
    running_flag_name,
):
    child_channels = pipeline_active_channels(pipeline_key)
    if not child_channels:
        await report_issue(
            f"❌ No active child channels for {running_flag_name} (Set {pipeline_key})"
        )
        globals()[running_flag_name] = False
        return

    child_index = 0
    disabled_channels = set()
    source_miss_streak = 0

    while globals()[running_flag_name]:
        source_channel_id = get_pipeline_source_id(pipeline_key)
        child_channels = pipeline_active_channels(pipeline_key)
        postable = [
            ch for ch in child_channels if ch not in disabled_channels
        ]

        current_msg_id = globals()[start_var_name]
        interval_minutes = globals()[interval_var_name]
        post_qty = globals()[post_qty_var_name]

        if current_msg_id is None:
            await asyncio.sleep(5)
            continue

        if not postable:
            await report_issue(
                f"🛑 All posting channels failed for {running_flag_name}"
            )
            globals()[running_flag_name] = False
            return

        # Check latest post in source channel
        latest_source_id = await get_source_latest_message_id(source_channel_id)
        if latest_source_id is not None and current_msg_id > latest_source_id:
            print(
                f"[{running_flag_name}] At msg {current_msg_id} > source latest {latest_source_id}. Waiting for new posts..."
            )
            total_sleep = max(1, interval_minutes) * 60
            for _ in range(total_sleep):
                if not globals()[running_flag_name]:
                    break
                await asyncio.sleep(1)
            continue

        target = postable[child_index % len(postable)]
        sent_count = 0

        while sent_count < post_qty and globals()[running_flag_name]:
            source_channel_id = get_pipeline_source_id(pipeline_key)
            if latest_source_id is not None and current_msg_id > latest_source_id:
                latest_source_id = await get_source_latest_message_id(source_channel_id)
                if latest_source_id is not None and current_msg_id > latest_source_id:
                    print(
                        f"[{running_flag_name}] Reached end of source posts (latest: {latest_source_id}). Waiting for new posts..."
                    )
                    break

            send_started = False
            try:
                msg = await fetch_source_message(
                    source_channel_id,
                    current_msg_id,
                )

                if not msg or isinstance(msg, MessageEmpty):
                    source_miss_streak += 1
                    current_msg_id += 1
                    globals()[start_var_name] = current_msg_id
                    save_pipeline_progress(pipeline_key, current_msg_id)

                    if latest_source_id is None and source_miss_streak >= SOURCE_ID_MISS_LIMIT:
                        await notify_source_id_exhausted(
                            running_flag_name,
                            start_var_name,
                            source_miss_streak,
                            source_channel_id,
                        )
                        return

                    await asyncio.sleep(0.05)
                    continue

                source_miss_streak = 0

                # Ensure message has content (media or text)
                has_media = isinstance(msg.media, (MessageMediaPhoto, MessageMediaDocument))
                has_text = bool(msg.message and msg.message.strip())

                if not has_media and not has_text:
                    # Service message or empty media — skip to next
                    current_msg_id += 1
                    globals()[start_var_name] = current_msg_id
                    save_pipeline_progress(pipeline_key, current_msg_id)
                    continue

                # -------- SEND EXACT POST WITHOUT BUTTONS OR FOOTER --------
                send_started = True
                await deliver_post_to_channel(target, msg)
                print(
                    f"[{running_flag_name}] Posted {current_msg_id} → {target}"
                )

                sent_count += 1
                posted_id = current_msg_id
                current_msg_id += 1
                globals()[start_var_name] = current_msg_id
                save_pipeline_progress(pipeline_key, current_msg_id, last_posted_id=posted_id)

                await asyncio.sleep(1)

            except FloodWaitError as e:
                print(f"FloodWait {e.seconds}s")
                await asyncio.sleep(e.seconds)

            except CHANNEL_POST_FAILURES as e:
                await mark_posting_channel_failed(
                    pipeline_key,
                    target,
                    running_flag_name,
                    disabled_channels,
                    e,
                )
                break

            except BotMethodInvalidError as e:
                await report_issue(
                    f"❌ Cannot read source `{source_channel_id}` msg `{current_msg_id}` as bot.\n"
                    f"Add this bot as **admin** in the master/source channel, then /run again.\n"
                    f"{e}"
                )
                globals()[running_flag_name] = False
                return

            except Exception as e:
                print(
                    f"Error msg {current_msg_id} → {target}: {e}"
                )
                if send_started:
                    await mark_posting_channel_failed(
                        pipeline_key,
                        target,
                        running_flag_name,
                        disabled_channels,
                        e,
                    )
                    break

                await report_issue(
                    f"⚠️ Error on source msg `{current_msg_id}` (not sent)\n"
                    f"{type(e).__name__}: {e}"
                )
                current_msg_id += 1
                globals()[start_var_name] = current_msg_id
                save_pipeline_progress(pipeline_key, current_msg_id)

        # -------- ROTATE CHANNEL --------
        child_index += 1
        postable_after = [
            ch
            for ch in pipeline_active_channels(pipeline_key)
            if ch not in disabled_channels
        ]
        if postable_after:
            child_index %= len(postable_after)

        # -------- ALL DEAD --------
        if postable_after and len(disabled_channels) >= len(child_channels):
            await report_issue(
                f"🛑 All channels disabled for {running_flag_name}"
            )
            globals()[running_flag_name] = False
            break

        print(
            f"[{running_flag_name}] Waiting {interval_minutes} mins..."
        )

        total_sleep = max(1, interval_minutes) * 60
        for _ in range(total_sleep):
            if not globals()[running_flag_name]:
                break
            await asyncio.sleep(1)

    print(f"{running_flag_name} stopped")

# ---------------- START EVERYTHING ----------------

if __name__ == "__main__":
    print("Starting Flask keep-alive server...")
    threading.Thread(target=run_web, daemon=True).start()

    print("Starting Friend Telegram bot...")

    async def startup():
        await bot.start(bot_token=BOT_TOKEN)
        me = await bot.get_me()
        print(f"Friend Bot ready — Logged in as @{me.username} ({me.id})")
        for pk in ("1", "2", "3"):
            print(f"Set {pk} — Source: {get_pipeline_source_id(pk)}, Channels: {len(pipeline_channels(pk))} configured")
            if runtime_config.get("is_running", {}).get(pk):
                ok, msg = await launch_pipeline(pk)
                print(f"Auto-resume Set {pk}: {msg} (ok={ok})")

    bot.loop.run_until_complete(startup())
    bot.run_until_disconnected()

