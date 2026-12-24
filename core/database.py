import sqlite3
from contextlib import contextmanager

from core.paths import DB_PATH, ensure_data_dir

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    nick TEXT NOT NULL DEFAULT '',
    logs TEXT NOT NULL DEFAULT '',
    platform TEXT NOT NULL DEFAULT 'telegram',
    bot_id TEXT NOT NULL DEFAULT '',
    chat_id TEXT NOT NULL DEFAULT '',
    vk_user_id TEXT NOT NULL DEFAULT '',
    use_sound INTEGER NOT NULL DEFAULT 1,
    screenshot_delay REAL NOT NULL DEFAULT 0.7,
    log_display_mode TEXT NOT NULL DEFAULT 'all',
    theme TEXT NOT NULL DEFAULT 'Dark Orange',
    bind_keycode INTEGER,
    verified_bot_id TEXT NOT NULL DEFAULT '',
    verified_chat_id TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS operations (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    status TEXT NOT NULL,
    platform TEXT NOT NULL,
    destination TEXT NOT NULL,
    photo_path TEXT,
    payload_json TEXT,
    event_json TEXT,
    vk_random_id INTEGER,
    vk_uploaded_json TEXT,
    vk_use_jpeg INTEGER NOT NULL DEFAULT 0,
    failures INTEGER NOT NULL DEFAULT 0,
    next_retry_at REAL,
    result_message TEXT,
    stats_counted INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL,
    finished_at REAL
);
"""


@contextmanager
def connect():
    ensure_data_dir()
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=ON")
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_schema():
    with connect() as conn:
        conn.executescript(SCHEMA)
        conn.execute("INSERT OR IGNORE INTO settings (id) VALUES (1)")
        columns = {row[1] for row in conn.execute("PRAGMA table_info(settings)")}
        added = False
        for name in ("sound_capture", "sound_success", "sound_error"):
            if name not in columns:
                conn.execute(f"ALTER TABLE settings ADD COLUMN {name} INTEGER NOT NULL DEFAULT 1")
                added = True
        if added:
            conn.execute(
                "UPDATE settings SET sound_capture = use_sound, sound_success = use_sound, sound_error = use_sound"
            )


def get_meta(key: str, default: str = None):
    with connect() as conn:
        row = conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
    if row is None:
        return default
    return row['value']


def set_meta(key: str, value: str):
    with connect() as conn:
        conn.execute(
            "INSERT INTO meta (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, value),
        )
