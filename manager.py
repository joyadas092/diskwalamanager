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
    MediaCaptionTooLongError,
    MessageTooLongError,
)
from telethon.tl.types import (
    MessageMediaPhoto,
    MessageMediaDocument,
    MessageEmpty,
)
from dotenv import load_dotenv

# ---------------- LOAD ENV ----------------

load_dotenv(Path(__file__).resolve().parent / ".env")

API_ID = int(os.getenv("API_ID"))
API_HASH = os.getenv("API_HASH")
BOT_TOKEN = os.getenv("BOT_TOKEN")

# ---------------- CONFIG ----------------

PIPELINE_KEYS = ("1", "2", "3", "4", "5")
DEFAULT_SOURCE_CHANNEL_ID = -1003324660206

DEFAULT_FOOTER = """<b>🤔 How to Open Links? | लिंक कैसे खोलें 👇</b>
<b><i><a href="https://t.me/howdisk/2">📖 View Tutorial</a></i></b>

😉<b>Join Backup 👇</b>
  t.me/+zSaZL31c2EM5N2E9
"""

DEFAULT_BUTTON_TEXT = "🔞 Fresh Videos  😉"
DEFAULT_BUTTON_URL = "https://t.me/viraldiskwala_bot?start=1"
DEFAULT_LINK_FILTER = "diskwala.com"

DEFAULT_SEED_PIPELINES = {
    "1": {
        "source_channel_id": DEFAULT_SOURCE_CHANNEL_ID,
        "channels": [
            -1003662286694,
            -1003440216101,
            -1003509258780,
            -1003610491355,
            -1003981620549,
            -1004203815831,
        ],
        "disabled": [],
        "interval_minutes": 30,
        "post_qty": 2,
        "start_msg_id": 5765,
        "current_msg_id": 7284,
        "last_posted_id": 7273,
        "footer_text": DEFAULT_FOOTER,
        "button_text": DEFAULT_BUTTON_TEXT,
        "button_url": DEFAULT_BUTTON_URL,
        "link_filter": DEFAULT_LINK_FILTER,
        "is_running": False,
    },
    "2": {
        "source_channel_id": DEFAULT_SOURCE_CHANNEL_ID,
        "channels": [
            -1004332767188,
            -1003729451436,
            -1003852141524,
            -1004482717052,
            -1003315790833,
            -1003655989898,
        ],
        "disabled": [],
        "interval_minutes": 30,
        "post_qty": 2,
        "start_msg_id": 1327,
        "current_msg_id": 2918,
        "last_posted_id": 2907,
        "footer_text": DEFAULT_FOOTER,
        "button_text": DEFAULT_BUTTON_TEXT,
        "button_url": DEFAULT_BUTTON_URL,
        "link_filter": DEFAULT_LINK_FILTER,
        "is_running": False,
    },
    "3": {
        "source_channel_id": DEFAULT_SOURCE_CHANNEL_ID,
        "channels": [
            -1004325018644,
            -1004384690409,
            -1004357248388,
            -1003786388714,
            -1003752049043,
        ],
        "disabled": [],
        "interval_minutes": 45,
        "post_qty": 2,
        "start_msg_id": 20130,
        "current_msg_id": 21329,
        "last_posted_id": 21318,
        "footer_text": DEFAULT_FOOTER,
        "button_text": "🥵Don't Click⏬",
        "button_url": DEFAULT_BUTTON_URL,
        "link_filter": DEFAULT_LINK_FILTER,
        "is_running": False,
    },
    "4": {
        "source_channel_id": DEFAULT_SOURCE_CHANNEL_ID,
        "channels": [],
        "disabled": [],
        "interval_minutes": 30,
        "post_qty": 1,
        "start_msg_id": None,
        "current_msg_id": None,
        "last_posted_id": None,
        "footer_text": DEFAULT_FOOTER,
        "button_text": DEFAULT_BUTTON_TEXT,
        "button_url": DEFAULT_BUTTON_URL,
        "link_filter": DEFAULT_LINK_FILTER,
        "is_running": False,
    },
    "5": {
        "source_channel_id": DEFAULT_SOURCE_CHANNEL_ID,
        "channels": [],
        "disabled": [],
        "interval_minutes": 30,
        "post_qty": 1,
        "start_msg_id": None,
        "current_msg_id": None,
        "last_posted_id": None,
        "footer_text": DEFAULT_FOOTER,
        "button_text": DEFAULT_BUTTON_TEXT,
        "button_url": DEFAULT_BUTTON_URL,
        "link_filter": DEFAULT_LINK_FILTER,
        "is_running": False,
    },
}

DEFAULT_CHANNEL_TITLES = {
    "-1003662286694": "Instagram trending 😉",
    "-1003440216101": "📑 Padhai Karo",
    "-1003509258780": "All India 😘",
    "-1003610491355": "Full Masti ❤️‍🔥",
    "-1003981620549": "Sofia backup",
    "-1004203815831": "Bengal Baddie 😛",
    "-1004332767188": "Backup Diskwala",
    "-1003729451436": "Muskan Ji",
    "-1003852141524": "Sonia Madam",
    "-1004482717052": "Beauty parlor 💰",
    "-1003315790833": "Afreen Khan",
    "-1003655989898": "Subhasree backup",
    "-1004325018644": "Hindi Books",
    "-1004384690409": "Sahoo Vauja 🤩",
    "-1004357248388": "Eclairs 🧸",
    "-1003786388714": "Ishita life",
    "-1003752049043": "New Ones 🍹",
}

DB_PATH = Path(__file__).resolve().parent / "bot_state.db"

MONGO_URI = (
    os.getenv("MANAGER_MONGO_URI")
    or os.getenv("MONGO_URI")
    or os.getenv("MONGODB_URI")
    or os.getenv("DATABASE_URI")
    or ""
).strip()
MONGO_DB_NAME = (os.getenv("MONGO_DB_NAME") or "diskwala_manager_bot").strip()

_mongo_pipelines = None
_mongo_titles = None
if MONGO_URI:
    try:
        from pymongo import MongoClient

        _mongo_client = MongoClient(MONGO_URI, serverSelectionTimeoutMS=5000)
        _uri_after_scheme = MONGO_URI.split("://", 1)[-1].split("?", 1)[0]
        _has_default_db = "/" in _uri_after_scheme and bool(_uri_after_scheme.split("/", 1)[1])
        _mongo_db = _mongo_client.get_default_database() if _has_default_db else _mongo_client[MONGO_DB_NAME]
        _mongo_client.admin.command("ping")
        _mongo_pipelines = _mongo_db["pipelines"]
        _mongo_titles = _mongo_db["channel_titles"]
        print(f"Connected to MongoDB ({_mongo_db.name}) for persistent state")
    except Exception as mongo_err:
        print(f"MongoDB init failed, falling back to local SQLite: {mongo_err}")
        _mongo_pipelines = None
        _mongo_titles = None

# Consecutive missing message ids fallback limit if source end cannot be queried.
SOURCE_ID_MISS_LIMIT = 150

LOG_USER_ID = 6796879431
ADMIN_USER_ID = LOG_USER_ID

# ---------------- RUNTIME STATE ----------------

PIPELINE_STATE = {}
CHANNEL_TITLES = {}
PIPELINE_TASKS = {pk: None for pk in PIPELINE_KEYS}
pending_admin_action = {}

# ---------------- TELETHON CLIENT ----------------

bot = TelegramClient("diskwala_bot", API_ID, API_HASH)


async def fetch_source_message(source_channel_id, message_id):
    """Fetch one message by id (GetMessages — not GetHistory). Bot must be in source channel."""
    result = await bot.get_messages(source_channel_id, ids=int(message_id))
    if isinstance(result, list):
        return result[0] if result else None
    return result


async def get_source_latest_message_id(source_channel_id):
    """Fetch the latest message ID currently in the source channel."""
    try:
        result = await bot.get_messages(int(source_channel_id), limit=1)
        if result and len(result) > 0:
            return result[0].id
    except Exception as err:
        print(f"Failed to fetch latest source id from {source_channel_id}: {err}")
    return None

# ---------------- FLASK KEEP ALIVE ----------------

app = Flask(__name__)


@app.route("/")
def home():
    return "Diskwala Bot Running", 200


def run_web():
    port = int(os.getenv("PORT") or 8080)
    app.run(host="0.0.0.0", port=port)

# ---------------- UTIL ----------------


def extract_filtered_links(text, link_filter=DEFAULT_LINK_FILTER):
    raw = (link_filter or DEFAULT_LINK_FILTER).strip()
    domains = [d.strip().lower() for d in raw.split(",") if d.strip()]
    if not domains:
        domains = [DEFAULT_LINK_FILTER]

    if "all" in domains or "*" in domains:
        return re.findall(r"https?://[^\s<>\"']+", text, flags=re.IGNORECASE)

    domain_pattern = "|".join(re.escape(d) for d in domains)
    return re.findall(
        rf"https?://[^\s<>\"']*(?:{domain_pattern})[^\s<>\"']*",
        text,
        flags=re.IGNORECASE,
    )


def _db_connect():
    conn = sqlite3.connect(DB_PATH, timeout=15)
    conn.row_factory = sqlite3.Row
    return conn


def _pipeline_doc_from_state(pk, st):
    return {
        "_id": str(pk),
        "pipeline_key": str(pk),
        "source_channel_id": int(st["source_channel_id"]),
        "channels": [int(c) for c in st["channels"]],
        "disabled": [int(c) for c in st["disabled"]],
        "interval_minutes": int(st["interval_minutes"]),
        "post_qty": int(st["post_qty"]),
        "start_msg_id": st["start_msg_id"],
        "current_msg_id": st["current_msg_id"],
        "last_posted_id": st["last_posted_id"],
        "footer_text": str(st["footer_text"]),
        "button_text": str(st["button_text"]),
        "button_url": str(st["button_url"]),
        "link_filter": str(st["link_filter"] or DEFAULT_LINK_FILTER),
        "is_running": bool(st["is_running"]),
    }


def init_db_and_load():
    """Initialize MongoDB (primary, if configured) + SQLite cache, seed missing sets/titles, and load state."""
    global PIPELINE_STATE, CHANNEL_TITLES

    with _db_connect() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS pipelines (
                pipeline_key TEXT PRIMARY KEY,
                source_channel_id INTEGER NOT NULL,
                channels_json TEXT NOT NULL,
                disabled_json TEXT NOT NULL,
                interval_minutes INTEGER NOT NULL,
                post_qty INTEGER NOT NULL,
                start_msg_id INTEGER,
                current_msg_id INTEGER,
                last_posted_id INTEGER,
                footer_text TEXT NOT NULL,
                button_text TEXT NOT NULL,
                button_url TEXT NOT NULL,
                link_filter TEXT NOT NULL DEFAULT 'diskwala.com',
                is_running INTEGER NOT NULL DEFAULT 0
            )
            """
        )
        cols = {
            row["name"]
            for row in conn.execute("PRAGMA table_info(pipelines)").fetchall()
        }
        if "link_filter" not in cols:
            conn.execute(
                "ALTER TABLE pipelines ADD COLUMN link_filter TEXT NOT NULL DEFAULT 'diskwala.com'"
            )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS channel_titles (
                channel_id TEXT PRIMARY KEY,
                title TEXT NOT NULL
            )
            """
        )

        existing_rows = {
            row["pipeline_key"]: dict(row)
            for row in conn.execute("SELECT * FROM pipelines").fetchall()
        }

        for pk in PIPELINE_KEYS:
            if pk not in existing_rows:
                seed = DEFAULT_SEED_PIPELINES[pk]
                conn.execute(
                    """
                    INSERT INTO pipelines (
                        pipeline_key, source_channel_id, channels_json, disabled_json,
                        interval_minutes, post_qty, start_msg_id, current_msg_id,
                        last_posted_id, footer_text, button_text, button_url,
                        link_filter, is_running
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        pk,
                        int(seed["source_channel_id"]),
                        json.dumps(seed["channels"]),
                        json.dumps(seed["disabled"]),
                        int(seed["interval_minutes"]),
                        int(seed["post_qty"]),
                        seed["start_msg_id"],
                        seed["current_msg_id"],
                        seed["last_posted_id"],
                        seed["footer_text"],
                        seed["button_text"],
                        seed["button_url"],
                        seed["link_filter"],
                        1 if seed["is_running"] else 0,
                    ),
                )

        for ch_id, title in DEFAULT_CHANNEL_TITLES.items():
            conn.execute(
                "INSERT OR IGNORE INTO channel_titles (channel_id, title) VALUES (?, ?)",
                (str(ch_id), str(title)),
            )

        conn.commit()

        PIPELINE_STATE = {}
        for row in conn.execute("SELECT * FROM pipelines").fetchall():
            pk = str(row["pipeline_key"])
            PIPELINE_STATE[pk] = {
                "source_channel_id": int(row["source_channel_id"]),
                "channels": [int(c) for c in json.loads(row["channels_json"])],
                "disabled": [int(c) for c in json.loads(row["disabled_json"])],
                "interval_minutes": int(row["interval_minutes"]),
                "post_qty": int(row["post_qty"]),
                "start_msg_id": row["start_msg_id"],
                "current_msg_id": row["current_msg_id"],
                "last_posted_id": row["last_posted_id"],
                "footer_text": str(row["footer_text"]),
                "button_text": str(row["button_text"]),
                "button_url": str(row["button_url"]),
                "link_filter": str(row["link_filter"] or DEFAULT_LINK_FILTER),
                "is_running": bool(row["is_running"]),
            }

        CHANNEL_TITLES = {
            str(row["channel_id"]): str(row["title"])
            for row in conn.execute("SELECT channel_id, title FROM channel_titles").fetchall()
        }

    # If MongoDB is configured, prefer MongoDB docs (and seed missing ones into MongoDB)
    if _mongo_pipelines is not None and _mongo_titles is not None:
        try:
            mongo_docs = {
                str(doc["_id"]): doc
                for doc in _mongo_pipelines.find({})
            }
            for pk in PIPELINE_KEYS:
                if pk in mongo_docs:
                    doc = mongo_docs[pk]
                    PIPELINE_STATE[pk] = {
                        "source_channel_id": int(doc["source_channel_id"]),
                        "channels": [int(c) for c in doc.get("channels", [])],
                        "disabled": [int(c) for c in doc.get("disabled", [])],
                        "interval_minutes": int(doc["interval_minutes"]),
                        "post_qty": int(doc["post_qty"]),
                        "start_msg_id": doc.get("start_msg_id"),
                        "current_msg_id": doc.get("current_msg_id"),
                        "last_posted_id": doc.get("last_posted_id"),
                        "footer_text": str(doc.get("footer_text", DEFAULT_FOOTER)),
                        "button_text": str(doc.get("button_text", DEFAULT_BUTTON_TEXT)),
                        "button_url": str(doc.get("button_url", DEFAULT_BUTTON_URL)),
                        "link_filter": str(doc.get("link_filter") or DEFAULT_LINK_FILTER),
                        "is_running": bool(doc.get("is_running", False)),
                    }
                else:
                    # First-time seed into MongoDB from local/default state
                    _mongo_pipelines.replace_one(
                        {"_id": pk},
                        _pipeline_doc_from_state(pk, PIPELINE_STATE[pk]),
                        upsert=True,
                    )

            mongo_titles = {
                str(doc["_id"]): str(doc["title"])
                for doc in _mongo_titles.find({})
                if doc.get("title")
            }
            for ch_id, title in CHANNEL_TITLES.items():
                if ch_id not in mongo_titles:
                    _mongo_titles.replace_one(
                        {"_id": ch_id},
                        {"_id": ch_id, "title": title},
                        upsert=True,
                    )
            CHANNEL_TITLES.update(mongo_titles)
            print(f"Loaded {len(PIPELINE_KEYS)} pipelines & {len(CHANNEL_TITLES)} channel titles from MongoDB")
        except Exception as mongo_err:
            print(f"MongoDB load failed, using SQLite state: {mongo_err}")


def save_pipeline_to_db(pipeline_key):
    pk = str(pipeline_key)
    st = PIPELINE_STATE[pk]
    if _mongo_pipelines is not None:
        try:
            _mongo_pipelines.replace_one(
                {"_id": pk},
                _pipeline_doc_from_state(pk, st),
                upsert=True,
            )
        except Exception as mongo_err:
            print(f"MongoDB save failed for pipeline {pk}: {mongo_err}")
    try:
        with _db_connect() as conn:
            conn.execute(
                """
                UPDATE pipelines SET
                    source_channel_id = ?,
                    channels_json = ?,
                    disabled_json = ?,
                    interval_minutes = ?,
                    post_qty = ?,
                    start_msg_id = ?,
                    current_msg_id = ?,
                    last_posted_id = ?,
                    footer_text = ?,
                    button_text = ?,
                    button_url = ?,
                    link_filter = ?,
                    is_running = ?
                WHERE pipeline_key = ?
                """,
                (
                    int(st["source_channel_id"]),
                    json.dumps([int(c) for c in st["channels"]]),
                    json.dumps([int(c) for c in st["disabled"]]),
                    int(st["interval_minutes"]),
                    int(st["post_qty"]),
                    st["start_msg_id"],
                    st["current_msg_id"],
                    st["last_posted_id"],
                    st["footer_text"],
                    st["button_text"],
                    st["button_url"],
                    st["link_filter"],
                    1 if st["is_running"] else 0,
                    pk,
                ),
            )
            conn.commit()
    except sqlite3.Error as db_err:
        print(f"DB save failed for pipeline {pk}: {db_err}")


def save_channel_title_to_db(channel_id, title):
    key = str(channel_id)
    title_str = str(title)
    CHANNEL_TITLES[key] = title_str
    if _mongo_titles is not None:
        try:
            _mongo_titles.replace_one(
                {"_id": key},
                {"_id": key, "title": title_str},
                upsert=True,
            )
        except Exception as mongo_err:
            print(f"MongoDB title save failed for {key}: {mongo_err}")
    try:
        with _db_connect() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO channel_titles (channel_id, title) VALUES (?, ?)",
                (key, title_str),
            )
            conn.commit()
    except sqlite3.Error as db_err:
        print(f"DB title save failed for {key}: {db_err}")


# ---------------- PIPELINE STATE HELPERS ----------------


def get_pipeline_state(pipeline_key):
    return PIPELINE_STATE[str(pipeline_key)]


def set_pipeline_start_id(pipeline_key, message_id):
    pk = str(pipeline_key)
    message_id = int(message_id)
    st = PIPELINE_STATE[pk]
    st["start_msg_id"] = message_id
    st["current_msg_id"] = message_id
    st["last_posted_id"] = None
    save_pipeline_to_db(pk)


def get_pipeline_start_id(pipeline_key):
    return PIPELINE_STATE[str(pipeline_key)]["start_msg_id"]


def save_pipeline_progress(pipeline_key, current_id, last_posted_id=None):
    pk = str(pipeline_key)
    st = PIPELINE_STATE[pk]
    st["current_msg_id"] = int(current_id)
    if last_posted_id is not None:
        st["last_posted_id"] = int(last_posted_id)
    save_pipeline_to_db(pk)


def get_pipeline_last_posted_id(pipeline_key):
    return PIPELINE_STATE[str(pipeline_key)]["last_posted_id"]


def get_pipeline_current_msg_id(pipeline_key):
    st = PIPELINE_STATE[str(pipeline_key)]
    if st["current_msg_id"] is not None:
        return st["current_msg_id"]
    return st["start_msg_id"]


def get_pipeline_source_channel(pipeline_key):
    return PIPELINE_STATE[str(pipeline_key)]["source_channel_id"]


def set_pipeline_source_channel(pipeline_key, source_channel_id):
    pk = str(pipeline_key)
    PIPELINE_STATE[pk]["source_channel_id"] = int(source_channel_id)
    save_pipeline_to_db(pk)


def set_pipeline_footer(pipeline_key, footer_text):
    pk = str(pipeline_key)
    PIPELINE_STATE[pk]["footer_text"] = footer_text
    save_pipeline_to_db(pk)


def set_pipeline_button_text(pipeline_key, button_text):
    pk = str(pipeline_key)
    PIPELINE_STATE[pk]["button_text"] = button_text
    save_pipeline_to_db(pk)


def set_pipeline_button_url(pipeline_key, button_url):
    pk = str(pipeline_key)
    PIPELINE_STATE[pk]["button_url"] = button_url
    save_pipeline_to_db(pk)


def get_pipeline_link_filter(pipeline_key):
    return PIPELINE_STATE[str(pipeline_key)].get("link_filter") or DEFAULT_LINK_FILTER


def set_pipeline_link_filter(pipeline_key, link_filter):
    pk = str(pipeline_key)
    PIPELINE_STATE[pk]["link_filter"] = (link_filter or DEFAULT_LINK_FILTER).strip()
    save_pipeline_to_db(pk)


def build_pipeline_buttons(pipeline_key):
    st = PIPELINE_STATE[str(pipeline_key)]
    btn_text = (st.get("button_text") or "").strip()
    btn_url = (st.get("button_url") or "").strip()
    if btn_text and btn_url:
        return [[Button.url(btn_text, btn_url)]]
    return None


def pipeline_is_running(pipeline_key):
    return bool(PIPELINE_STATE[str(pipeline_key)]["is_running"])


def set_pipeline_running(pipeline_key, running):
    pk = str(pipeline_key)
    PIPELINE_STATE[pk]["is_running"] = bool(running)
    save_pipeline_to_db(pk)


def stop_pipeline(pipeline_key):
    pk = str(pipeline_key)
    set_pipeline_running(pk, False)
    task = PIPELINE_TASKS.get(pk)
    if task and not task.done():
        task.cancel()
    PIPELINE_TASKS[pk] = None


def is_admin(user_id):
    return user_id == ADMIN_USER_ID


def pipeline_channels(pipeline_key):
    return list(PIPELINE_STATE[str(pipeline_key)]["channels"])


def pipeline_disabled_set(pipeline_key):
    return set(int(c) for c in PIPELINE_STATE[str(pipeline_key)]["disabled"])


def pipeline_active_channels(pipeline_key):
    disabled = pipeline_disabled_set(pipeline_key)
    return [ch for ch in pipeline_channels(pipeline_key) if ch not in disabled]


def set_pipeline_interval(pipeline_key, minutes):
    pk = str(pipeline_key)
    PIPELINE_STATE[pk]["interval_minutes"] = max(1, int(minutes))
    save_pipeline_to_db(pk)


def set_pipeline_post_qty(pipeline_key, qty):
    pk = str(pipeline_key)
    PIPELINE_STATE[pk]["post_qty"] = max(1, int(qty))
    save_pipeline_to_db(pk)


def toggle_pipeline_channel(pipeline_key, channel_id):
    pk = str(pipeline_key)
    channel_id = int(channel_id)
    st = PIPELINE_STATE[pk]
    if channel_id not in st["channels"]:
        return False, "Channel not in list"

    if channel_id in st["disabled"]:
        st["disabled"].remove(channel_id)
        enabled = True
    else:
        st["disabled"].append(channel_id)
        enabled = False

    save_pipeline_to_db(pk)
    state = "enabled ✅" if enabled else "disabled ❌"
    return True, f"`{channel_id}` {state}"


def add_pipeline_channel(pipeline_key, channel_id):
    pk = str(pipeline_key)
    channel_id = int(channel_id)
    st = PIPELINE_STATE[pk]
    if channel_id in st["channels"]:
        return False, "Already in list"
    st["channels"].append(channel_id)
    if channel_id in st["disabled"]:
        st["disabled"].remove(channel_id)
    save_pipeline_to_db(pk)
    return True, f"Added `{channel_id}`"


def remove_pipeline_channel(pipeline_key, channel_id):
    pk = str(pipeline_key)
    channel_id = int(channel_id)
    st = PIPELINE_STATE[pk]
    if channel_id not in st["channels"]:
        return False, "Not in list"
    st["channels"].remove(channel_id)
    if channel_id in st["disabled"]:
        st["disabled"].remove(channel_id)
    save_pipeline_to_db(pk)
    return True, f"Removed `{channel_id}`"


async def notify_source_id_exhausted(
    pipeline_key, miss_streak, source_channel_id
):
    current_msg_id = get_pipeline_current_msg_id(pipeline_key) or 0
    last_posted = get_pipeline_last_posted_id(pipeline_key)
    last_posted_line = f"\nLast posted msg id: `{last_posted}`" if last_posted is not None else ""
    await report_issue(
        f"🛑 `Set {pipeline_key}` auto-stopped\n"
        f"No message at `{miss_streak}` ids in a row (from `{current_msg_id - miss_streak}`)."
        f"{last_posted_line}\n"
        f"Source: `{source_channel_id}`\n"
        f"Likely past last post — set a new start id or use /stopbot."
    )
    set_pipeline_running(pipeline_key, False)


CHANNEL_POST_FAILURES = (
    PeerIdInvalidError,
    ChannelPrivateError,
    ChatWriteForbiddenError,
    ChatRestrictedError,
    UserBannedInChannelError,
)


async def deliver_post_to_channel(target, msg, new_text, selected_button):
    """Send to one child channel; text-only fallback if media is restricted or caption is too long."""
    if isinstance(msg.media, (MessageMediaPhoto, MessageMediaDocument)):
        if len(new_text) <= 1024:
            try:
                await bot.send_file(
                    target,
                    msg.media,
                    caption=new_text,
                    buttons=selected_button,
                    parse_mode="html",
                )
                return
            except (ChatRestrictedError, MediaCaptionTooLongError) as media_err:
                print(f"Media send fallback in {target} ({type(media_err).__name__}), sending text-only")
        else:
            print(f"Caption >1024 chars for {target}, sending text-only")

    await bot.send_message(
        target,
        new_text,
        buttons=selected_button,
        parse_mode="html",
        link_preview=True,
    )


async def mark_posting_channel_failed(
    pipeline_key, target, disabled_channels, error
):
    pk = str(pipeline_key)
    channel_id = int(target)
    disabled_channels.add(channel_id)
    st = PIPELINE_STATE[pk]
    if channel_id not in st["disabled"]:
        st["disabled"].append(channel_id)
        save_pipeline_to_db(pk)

    await report_issue(
        f"❌ Skipping channel `{target}` for `Set {pk}`\n"
        f"{type(error).__name__}: {error}\n"
        f"Turned off in /admin (✅ to re-enable when fixed)."
    )
    print(f"Skipped {target}: {error}")


def admin_pipeline_title(pipeline_key):
    return f"Set {pipeline_key} — Pipeline {pipeline_key} (Diskwala)"


def build_admin_main_buttons():
    return [
        [
            Button.inline("📦 Set 1", b"adm:p1"),
            Button.inline("📦 Set 2", b"adm:p2"),
            Button.inline("📦 Set 3", b"adm:p3"),
        ],
        [
            Button.inline("📦 Set 4", b"adm:p4"),
            Button.inline("📦 Set 5", b"adm:p5"),
        ],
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

    if not refresh and CHANNEL_TITLES.get(key):
        return CHANNEL_TITLES[key]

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
        save_channel_title_to_db(key, title)
        return title
    except Exception as fetch_error:
        print(f"Channel title lookup failed for {channel_id}: {fetch_error}")
        fallback = CHANNEL_TITLES.get(key) or f"Channel {key[-6:]}"
        return fallback


async def build_admin_pipeline_buttons(pipeline_key):
    pk = str(pipeline_key)
    st = PIPELINE_STATE[pk]
    interval = st["interval_minutes"]
    qty = st["post_qty"]
    rows = [
        [
            Button.inline(
                "⏹ Stop" if pipeline_is_running(pk) else "▶ Run",
                f"adm:{'stop' if pipeline_is_running(pk) else 'run'}:{pk}".encode(),
            ),
            Button.inline("✏ Start ID", f"adm:set:{pk}".encode()),
        ],
        [
            Button.inline("📡 Source Channel", f"adm:src:{pk}".encode()),
            Button.inline("📝 Edit Footer", f"adm:ftr:{pk}".encode()),
        ],
        [
            Button.inline("🔘 Button Text", f"adm:btnt:{pk}".encode()),
            Button.inline("🔗 Button URL", f"adm:btnu:{pk}".encode()),
        ],
        [
            Button.inline("🔍 Link Filter", f"adm:lnk:{pk}".encode()),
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
    rows.append([Button.inline("« Back", b"adm:home")])
    return rows


def _safe_md_code(val):
    return str(val).replace("`", "'")


async def admin_pipeline_text(pipeline_key):
    pk = str(pipeline_key)
    st = PIPELINE_STATE[pk]
    start_id = st["start_msg_id"]
    last_posted_id = st["last_posted_id"]
    current_scan_id = get_pipeline_current_msg_id(pk)
    source_id = st["source_channel_id"]
    source_title = await fetch_channel_title(source_id)
    running_label = "🟢 Running" if pipeline_is_running(pk) else "⚪ Stopped"

    footer_preview = shorten_button_text(st["footer_text"], max_len=70) or "(empty)"
    btn_text = st["button_text"] or "(none)"
    btn_url = st["button_url"] or "(none)"

    lines = [
        f"**{admin_pipeline_title(pk)}**",
        "",
        f"Status: {running_label}",
        f"Source: `{source_id}` (**{_safe_md_code(source_title)}**)",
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
            f"Interval: `{st['interval_minutes']}` min | Post qty: `{st['post_qty']}`",
            f"Link filter: `{_safe_md_code(st['link_filter'])}`",
            f"Button: `{_safe_md_code(btn_text)}` → `{_safe_md_code(btn_url)}`",
            f"Footer: `{_safe_md_code(footer_preview)}`",
            "",
            "**Channels:**",
        ]
    )

    disabled = pipeline_disabled_set(pk)
    channels = pipeline_channels(pk)
    if not channels:
        lines.append("_No channels added yet. Tap ➕ Add channel below._")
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
        ]
    )
    if pk == "1":
        lines.append("Commands: `/interval_120`, `/postqty_2`, `/addch1_ID`, `/footer1`")
    else:
        lines.append(
            f"Commands: `/interval{pk}_120`, `/postqty{pk}_2`, `/addch{pk}_ID`, `/footer{pk}`"
        )
    return "\n".join(lines)


init_db_and_load()


async def launch_pipeline(pipeline_key):
    pk = str(pipeline_key)
    if pk not in PIPELINE_KEYS:
        return False, "Invalid set"

    existing_task = PIPELINE_TASKS.get(pk)
    if existing_task and not existing_task.done() and pipeline_is_running(pk):
        return False, "Already running"

    if existing_task and not existing_task.done():
        existing_task.cancel()
        try:
            await existing_task
        except (asyncio.CancelledError, Exception):
            pass

    if get_pipeline_current_msg_id(pk) is None:
        return False, "Set start message id first"

    if not pipeline_active_channels(pk):
        return False, "No active channels in this set"

    set_pipeline_running(pk, True)
    PIPELINE_TASKS[pk] = asyncio.create_task(run_pipeline(pk))
    return True, f"Set {pk} started 🚀"


# ---------------- REPORT ----------------


async def report_issue(issue_text):
    try:
        await bot.send_message(LOG_USER_ID, issue_text)
    except Exception as report_error:
        print(f"Failed to send issue log: {report_error}")


# ---------------- START COMMAND ----------------


@bot.on(events.NewMessage(pattern=r"^/start"))
async def start(event):
    txt = """
𝑱𝒐𝒊𝒏 𝑭𝒐𝒓 𝑫𝒊𝒔𝒌𝒘𝒂𝒍𝒂 𝑽𝒊𝒅𝒆𝒐𝒔 ⏬⏬

https://t.me/viral_diskwala_bot
"""
    await event.respond(txt)


@bot.on(events.NewMessage(pattern=r"^/admin$"))
async def admin_menu(event):
    if not is_admin(event.sender_id):
        return

    await event.respond(
        "**Admin panel** — pick a channel set to configure:",
        buttons=build_admin_main_buttons(),
        parse_mode="md",
    )


@bot.on(events.NewMessage(pattern=r"^/cancel$"))
async def cancel_pending(event):
    if not is_admin(event.sender_id):
        return
    if event.sender_id in pending_admin_action:
        del pending_admin_action[event.sender_id]
        await event.respond("Cancelled pending action.")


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
            "**Admin panel** — pick a channel set:",
            buttons=build_admin_main_buttons(),
        )
        await event.answer()
        return

    if action.startswith("p") and len(action) == 2 and action[1] in PIPELINE_KEYS:
        pipeline_key = action[1]
        await event.edit(
            await admin_pipeline_text(pipeline_key),
            buttons=await build_admin_pipeline_buttons(pipeline_key),
            parse_mode="md",
        )
        await event.answer()
        return

    if action.startswith("i") and len(action) == 2 and action[1] in PIPELINE_KEYS and len(parts) == 3:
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

    if action.startswith("q") and len(action) == 2 and action[1] in PIPELINE_KEYS and len(parts) == 3:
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

    if action == "run" and len(parts) == 3 and parts[2] in PIPELINE_KEYS:
        pipeline_key = parts[2]
        ok, msg = await launch_pipeline(pipeline_key)
        await event.edit(
            await admin_pipeline_text(pipeline_key),
            buttons=await build_admin_pipeline_buttons(pipeline_key),
            parse_mode="md",
        )
        await event.answer(msg[:200], alert=not ok)
        return

    if action == "stop" and len(parts) == 3 and parts[2] in PIPELINE_KEYS:
        pipeline_key = parts[2]
        stop_pipeline(pipeline_key)
        await event.edit(
            await admin_pipeline_text(pipeline_key),
            buttons=await build_admin_pipeline_buttons(pipeline_key),
            parse_mode="md",
        )
        await event.answer(f"Set {pipeline_key} stopped 🛑")
        return

    if action == "set" and len(parts) == 3 and parts[2] in PIPELINE_KEYS:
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

    if action == "src" and len(parts) == 3 and parts[2] in PIPELINE_KEYS:
        pipeline_key = parts[2]
        pending_admin_action[event.sender_id] = {
            "action": "set_source_channel",
            "pipeline": pipeline_key,
        }
        current_src = get_pipeline_source_channel(pipeline_key)
        await event.answer(
            f"Send new source channel id (e.g. -1001234567890). Current: {current_src}",
            alert=True,
        )
        return

    if action == "ftr" and len(parts) == 3 and parts[2] in PIPELINE_KEYS:
        pipeline_key = parts[2]
        pending_admin_action[event.sender_id] = {
            "action": "edit_footer",
            "pipeline": pipeline_key,
        }
        await event.answer(
            "Send new footer text in chat (HTML supported, or send 'clear' for empty).",
            alert=True,
        )
        return

    if action == "btnt" and len(parts) == 3 and parts[2] in PIPELINE_KEYS:
        pipeline_key = parts[2]
        pending_admin_action[event.sender_id] = {
            "action": "edit_button_text",
            "pipeline": pipeline_key,
        }
        current_txt = PIPELINE_STATE[pipeline_key]["button_text"]
        await event.answer(
            f"Send new button text (or 'clear' to hide button). Current: {current_txt[:60]}",
            alert=True,
        )
        return

    if action == "btnu" and len(parts) == 3 and parts[2] in PIPELINE_KEYS:
        pipeline_key = parts[2]
        pending_admin_action[event.sender_id] = {
            "action": "edit_button_url",
            "pipeline": pipeline_key,
        }
        current_url = PIPELINE_STATE[pipeline_key]["button_url"]
        await event.answer(
            f"Send new button URL (https://...). Current: {current_url[:80]}",
            alert=True,
        )
        return

    if action == "lnk" and len(parts) == 3 and parts[2] in PIPELINE_KEYS:
        pipeline_key = parts[2]
        pending_admin_action[event.sender_id] = {
            "action": "edit_link_filter",
            "pipeline": pipeline_key,
        }
        current_filter = get_pipeline_link_filter(pipeline_key)
        await event.answer(
            f"Send domain(s) to filter, comma-separated (e.g. diskwala.com or site1.com, site2.in or 'all'). Current: {current_filter[:60]}",
            alert=True,
        )
        return

    if action.startswith("t") and len(action) == 2 and action[1] in PIPELINE_KEYS and len(parts) == 3:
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

    if action.startswith("r") and len(action) == 2 and action[1] in PIPELINE_KEYS and len(parts) == 3:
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

    if action.startswith("a") and len(action) == 2 and action[1] in PIPELINE_KEYS:
        pipeline_key = action[1]
        pending_admin_action[event.sender_id] = {
            "action": "add_channel",
            "pipeline": pipeline_key,
        }
        await event.answer("Send channel id (e.g. -1001234567890)", alert=True)
        return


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

    act = pending.get("action")
    pipeline_key = pending["pipeline"]

    if act in ("add_channel", "set_start_id", "set_source_channel"):
        if not re.match(r"^-?\d+$", text):
            await event.respond("Please send a valid integer ID (or /cancel).")
            return
        val = int(text)
        del pending_admin_action[event.sender_id]

        if act == "add_channel":
            ok, msg = add_pipeline_channel(pipeline_key, val)
            if ok:
                channel_name = await fetch_channel_title(val, refresh=True)
                msg = f"Added **{channel_name}**"
        elif act == "set_start_id":
            set_pipeline_start_id(pipeline_key, val)
            msg = f"Set {pipeline_key} start msg id = `{val}`"
        else:
            set_pipeline_source_channel(pipeline_key, val)
            src_name = await fetch_channel_title(val, refresh=True)
            msg = f"Set {pipeline_key} source channel = `{val}` (**{_safe_md_code(src_name)}**)"

        await event.respond(
            await admin_pipeline_text(pipeline_key),
            buttons=await build_admin_pipeline_buttons(pipeline_key),
            parse_mode="md",
        )
        return

    if act == "edit_footer":
        del pending_admin_action[event.sender_id]
        new_footer = "" if text.lower() == "clear" else text
        set_pipeline_footer(pipeline_key, new_footer)
        await event.respond(
            await admin_pipeline_text(pipeline_key),
            buttons=await build_admin_pipeline_buttons(pipeline_key),
            parse_mode="md",
        )
        return

    if act == "edit_button_text":
        del pending_admin_action[event.sender_id]
        new_btn_text = "" if text.lower() == "clear" else text
        set_pipeline_button_text(pipeline_key, new_btn_text)
        await event.respond(
            await admin_pipeline_text(pipeline_key),
            buttons=await build_admin_pipeline_buttons(pipeline_key),
            parse_mode="md",
        )
        return

    if act == "edit_button_url":
        if text.lower() != "clear" and not re.match(r"^https?://\S+$", text, re.IGNORECASE):
            await event.respond("Please send a valid URL starting with http:// or https:// (or 'clear', or /cancel).")
            return
        del pending_admin_action[event.sender_id]
        new_btn_url = "" if text.lower() == "clear" else text
        set_pipeline_button_url(pipeline_key, new_btn_url)
        await event.respond(
            await admin_pipeline_text(pipeline_key),
            buttons=await build_admin_pipeline_buttons(pipeline_key),
            parse_mode="md",
        )
        return

    if act == "edit_link_filter":
        del pending_admin_action[event.sender_id]
        set_pipeline_link_filter(pipeline_key, text)
        await event.respond(
            await admin_pipeline_text(pipeline_key),
            buttons=await build_admin_pipeline_buttons(pipeline_key),
            parse_mode="md",
        )
        return


# =========================================================
# ================= PIPELINE 1-5 COMMANDS =================
# =========================================================


def _resolve_pk(group_val):
    return group_val if group_val in PIPELINE_KEYS else "1"


@bot.on(events.NewMessage(pattern=r"^/startfrom([1-5])?(?:_|\s+)(\d+)$"))
async def startfrom_cmd(event):
    if not is_admin(event.sender_id):
        return
    pk = _resolve_pk(event.pattern_match.group(1))
    val = int(event.pattern_match.group(2))
    set_pipeline_start_id(pk, val)
    await event.respond(f"✅ Pipeline {pk} Start ID = {val}")


@bot.on(events.NewMessage(pattern=r"^/interval([1-5])?(?:_|\s+)(\d+)$"))
async def interval_cmd(event):
    if not is_admin(event.sender_id):
        return
    pk = _resolve_pk(event.pattern_match.group(1))
    val = int(event.pattern_match.group(2))
    set_pipeline_interval(pk, val)
    await event.respond(f"⏱ Pipeline {pk} Interval = {val} min")


@bot.on(events.NewMessage(pattern=r"^/postqty([1-5])?(?:_|\s+)(\d+)$"))
async def postqty_cmd(event):
    if not is_admin(event.sender_id):
        return
    pk = _resolve_pk(event.pattern_match.group(1))
    val = int(event.pattern_match.group(2))
    set_pipeline_post_qty(pk, val)
    await event.respond(f"📦 Pipeline {pk} Qty = {val}")


@bot.on(events.NewMessage(pattern=r"^/footer([1-5])?(?:\s+([\s\S]+))?$"))
async def footer_cmd(event):
    if not is_admin(event.sender_id):
        return
    pk = _resolve_pk(event.pattern_match.group(1))
    new_footer = event.pattern_match.group(2)
    if not new_footer:
        reply = await event.get_reply_message()
        new_footer = reply.text if reply else None
    if not new_footer:
        await event.respond(
            f"Send `/footer{pk} your footer text`, or reply `/footer{pk}` to a message."
        )
        return
    set_pipeline_footer(pk, new_footer.strip())
    await event.respond(f"✅ Pipeline {pk} footer updated")


@bot.on(events.NewMessage(pattern=r"^/run([1-5])?$"))
async def run_cmd(event):
    if not is_admin(event.sender_id):
        return
    pk = _resolve_pk(event.pattern_match.group(1))
    ok, msg = await launch_pipeline(pk)
    await event.respond(msg if ok else f"❌ {msg}")


@bot.on(events.NewMessage(pattern=r"^/stopbot_?([1-5])?$"))
async def stop_cmd(event):
    if not is_admin(event.sender_id):
        return
    pk = _resolve_pk(event.pattern_match.group(1))
    stop_pipeline(pk)
    await event.respond(f"🛑 Pipeline {pk} stopped")


@bot.on(events.NewMessage(pattern=r"^/addch([1-5])_(-?\d+)$"))
async def addch_cmd(event):
    if not is_admin(event.sender_id):
        return
    pk = event.pattern_match.group(1)
    ok, msg = add_pipeline_channel(pk, int(event.pattern_match.group(2)))
    await event.respond(msg)


@bot.on(events.NewMessage(pattern=r"^/removech([1-5])_(-?\d+)$"))
async def removech_cmd(event):
    if not is_admin(event.sender_id):
        return
    pk = event.pattern_match.group(1)
    ok, msg = remove_pipeline_channel(pk, int(event.pattern_match.group(2)))
    await event.respond(msg)


# =========================================================
# ==================== MAIN PIPELINE ======================
# =========================================================


async def run_pipeline(pipeline_key):
    pk = str(pipeline_key)
    try:
        await _run_pipeline_loop(pk)
    except asyncio.CancelledError:
        print(f"[Set {pk}] Task cancelled cleanly")
        set_pipeline_running(pk, False)
    except Exception as pipeline_error:
        print(f"Set {pk} crashed: {pipeline_error}")
        await report_issue(
            f"⚠️ `Set {pk}` crashed\n"
            f"{type(pipeline_error).__name__}: {pipeline_error}"
        )
        set_pipeline_running(pk, False)


async def _run_pipeline_loop(pipeline_key):
    pk = str(pipeline_key)
    child_channels = pipeline_active_channels(pk)
    if not child_channels:
        await report_issue(
            f"❌ No active child channels for Set {pk}"
        )
        set_pipeline_running(pk, False)
        return

    child_index = 0
    disabled_channels = set()
    source_miss_streak = 0

    while pipeline_is_running(pk):
        st = PIPELINE_STATE[pk]
        source_channel_id = st["source_channel_id"]
        child_channels = pipeline_active_channels(pk)
        postable = [
            ch for ch in child_channels if ch not in disabled_channels
        ]

        current_msg_id = get_pipeline_current_msg_id(pk)
        interval_minutes = st["interval_minutes"]
        post_qty = st["post_qty"]

        if current_msg_id is None:
            await asyncio.sleep(5)
            continue

        if not postable:
            await report_issue(
                f"🛑 All posting channels failed for Set {pk}"
            )
            set_pipeline_running(pk, False)
            return

        # Check latest post in source channel
        latest_source_id = await get_source_latest_message_id(source_channel_id)
        if latest_source_id is not None and current_msg_id > latest_source_id:
            print(
                f"[Set {pk}] At msg {current_msg_id} > source latest {latest_source_id}. Waiting for new posts..."
            )
            total_sleep = max(1, interval_minutes) * 60
            for _ in range(total_sleep):
                if not pipeline_is_running(pk):
                    break
                await asyncio.sleep(1)
            continue

        target = postable[child_index % len(postable)]
        sent_count = 0

        while sent_count < post_qty and pipeline_is_running(pk):
            # Re-read live settings each iteration in case admin changed them
            st = PIPELINE_STATE[pk]
            source_channel_id = st["source_channel_id"]
            current_msg_id = get_pipeline_current_msg_id(pk)

            if latest_source_id is not None and current_msg_id > latest_source_id:
                latest_source_id = await get_source_latest_message_id(source_channel_id)
                if latest_source_id is not None and current_msg_id > latest_source_id:
                    print(
                        f"[Set {pk}] Reached end of source posts (latest: {latest_source_id}). Waiting for new posts..."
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
                    save_pipeline_progress(pk, current_msg_id)

                    if latest_source_id is None and source_miss_streak >= SOURCE_ID_MISS_LIMIT:
                        await notify_source_id_exhausted(
                            pk,
                            source_miss_streak,
                            source_channel_id,
                        )
                        return

                    await asyncio.sleep(0.05)
                    continue

                source_miss_streak = 0
                text = msg.text or msg.caption

                if not text:
                    current_msg_id += 1
                    save_pipeline_progress(pk, current_msg_id)
                    continue

                links = extract_filtered_links(text, st["link_filter"])
                if not links:
                    current_msg_id += 1
                    save_pipeline_progress(pk, current_msg_id)
                    continue

                links_block = "\n\n➡️".join(links)
                footer_text = st["footer_text"]
                new_text = f"""🎬 Vdo 😍** 🔗🔗यह रहा वीडियो लिंक 👇**

{links_block}

{footer_text}
"""
                selected_button = build_pipeline_buttons(pk)

                # -------- SEND --------
                send_started = True
                await deliver_post_to_channel(
                    target, msg, new_text, selected_button
                )
                print(
                    f"[Set {pk}] Posted {current_msg_id} → {target}"
                )

                sent_count += 1
                posted_id = current_msg_id
                current_msg_id += 1
                save_pipeline_progress(pk, current_msg_id, last_posted_id=posted_id)

                await asyncio.sleep(1)

            except FloodWaitError as e:
                print(f"FloodWait {e.seconds}s")
                await asyncio.sleep(e.seconds)

            except CHANNEL_POST_FAILURES as e:
                await mark_posting_channel_failed(
                    pk,
                    target,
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
                set_pipeline_running(pk, False)
                return

            except Exception as e:
                print(
                    f"Skipping source msg {current_msg_id} (target {target}) due to error: {type(e).__name__}: {e}"
                )
                await report_issue(
                    f"⚠️ Skipped source msg `{current_msg_id}` for `Set {pk}` (trying next post)\n"
                    f"{type(e).__name__}: {e}"
                )
                current_msg_id += 1
                save_pipeline_progress(pk, current_msg_id)
                continue

        # -------- ROTATE CHANNEL --------
        child_index += 1
        postable_after = [
            ch
            for ch in pipeline_active_channels(pk)
            if ch not in disabled_channels
        ]
        if postable_after:
            child_index %= len(postable_after)

        # -------- ALL DEAD --------
        if postable_after and len(disabled_channels) >= len(child_channels):
            await report_issue(
                f"🛑 All channels disabled for Set {pk}"
            )
            set_pipeline_running(pk, False)
            break

        interval_minutes = PIPELINE_STATE[pk]["interval_minutes"]
        print(
            f"[Set {pk}] Waiting {interval_minutes} mins..."
        )

        total_sleep = max(1, interval_minutes) * 60
        for _ in range(total_sleep):
            if not pipeline_is_running(pk):
                break
            await asyncio.sleep(1)

    print(f"Set {pk} stopped")


# ---------------- START EVERYTHING ----------------

if __name__ == "__main__":

    print("Starting Flask keep-alive server...")

    threading.Thread(target=run_web, daemon=True).start()

    print("Starting Telegram bot...")

    async def startup():
        await bot.start(bot_token=BOT_TOKEN)
        print("Bot ready — source messages fetched by id via bot (no chat history)")
        # Auto-resume any pipelines that were running before restart
        for pk in PIPELINE_KEYS:
            if pipeline_is_running(pk):
                if get_pipeline_current_msg_id(pk) is not None and pipeline_active_channels(pk):
                    print(f"Auto-resuming Set {pk} from msg {get_pipeline_current_msg_id(pk)}...")
                    PIPELINE_TASKS[pk] = asyncio.create_task(run_pipeline(pk))
                else:
                    set_pipeline_running(pk, False)

    bot.loop.run_until_complete(startup())
    bot.run_until_disconnected()
