"""Tiny SQLite layer. Single-file, no ORM needed."""
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path

import os
_DB_DIR = Path(os.getenv("DB_DIR", str(Path(__file__).parent)))
_DB_DIR.mkdir(parents=True, exist_ok=True)
DB_PATH = _DB_DIR / "bulk_emails.db"


SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    tg_id           INTEGER PRIMARY KEY,
    username        TEXT,
    account_type    TEXT,            -- 'personal' | 'workspace'

    -- SMTP path
    smtp_host       TEXT,
    smtp_port       INTEGER,
    smtp_user       TEXT,
    smtp_pass       TEXT,

    -- Gmail OAuth path
    google_email        TEXT,
    google_refresh_tok  TEXT,

    -- which backend to use: 'smtp' | 'gmail'
    backend         TEXT DEFAULT 'smtp',

    from_name       TEXT,
    created_at      INTEGER
);

CREATE TABLE IF NOT EXISTS subscriptions (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    tg_id           INTEGER,
    plan_code       TEXT,
    daily_limit     INTEGER,
    start_ts        INTEGER,
    end_ts          INTEGER,
    active          INTEGER DEFAULT 1,
    tx_ref          TEXT UNIQUE
);

CREATE TABLE IF NOT EXISTS daily_usage (
    tg_id           INTEGER,
    day             TEXT,            -- YYYY-MM-DD (UTC)
    sent            INTEGER DEFAULT 0,
    PRIMARY KEY (tg_id, day)
);

CREATE TABLE IF NOT EXISTS pending_payments (
    tx_ref          TEXT PRIMARY KEY,
    tg_id           INTEGER,
    plan_code       TEXT,
    created_at      INTEGER
);
"""

# Columns added after v1 — migrate existing DBs.
_MIGRATIONS = [
    "ALTER TABLE users ADD COLUMN google_email TEXT",
    "ALTER TABLE users ADD COLUMN google_refresh_tok TEXT",
    "ALTER TABLE users ADD COLUMN backend TEXT DEFAULT 'smtp'",
]


@contextmanager
def conn():
    c = sqlite3.connect(DB_PATH)
    c.row_factory = sqlite3.Row
    try:
        yield c
        c.commit()
    finally:
        c.close()


def init():
    with conn() as c:
        c.executescript(SCHEMA)
        for stmt in _MIGRATIONS:
            try:
                c.execute(stmt)
            except sqlite3.OperationalError:
                pass  # already applied


# ---------------- user ----------------
def upsert_user(tg_id: int, username: str | None):
    with conn() as c:
        c.execute(
            "INSERT INTO users(tg_id, username, created_at) VALUES(?,?,?) "
            "ON CONFLICT(tg_id) DO UPDATE SET username=excluded.username",
            (tg_id, username, int(time.time())),
        )


def set_account_type(tg_id: int, account_type: str):
    with conn() as c:
        c.execute("UPDATE users SET account_type=? WHERE tg_id=?", (account_type, tg_id))


def set_smtp(tg_id: int, host: str, port: int, user: str, password: str, from_name: str):
    with conn() as c:
        c.execute(
            "UPDATE users SET backend='smtp', smtp_host=?, smtp_port=?, smtp_user=?, smtp_pass=?, from_name=? WHERE tg_id=?",
            (host, port, user, password, from_name, tg_id),
        )


def set_gmail_oauth(tg_id: int, email: str, refresh_token: str, from_name: str | None = None):
    with conn() as c:
        if from_name is None:
            c.execute(
                "UPDATE users SET backend='gmail', google_email=?, google_refresh_tok=?, "
                "from_name=COALESCE(from_name, ?) WHERE tg_id=?",
                (email, refresh_token, email.split("@")[0], tg_id),
            )
        else:
            c.execute(
                "UPDATE users SET backend='gmail', google_email=?, google_refresh_tok=?, from_name=? WHERE tg_id=?",
                (email, refresh_token, from_name, tg_id),
            )


def get_user(tg_id: int):
    with conn() as c:
        return c.execute("SELECT * FROM users WHERE tg_id=?", (tg_id,)).fetchone()


def has_mail_backend(row) -> bool:
    if not row:
        return False
    if row["backend"] == "gmail":
        return bool(row["google_refresh_tok"])
    return bool(row["smtp_host"])


# ---------------- subscription ----------------
def create_pending(tx_ref: str, tg_id: int, plan_code: str):
    with conn() as c:
        c.execute(
            "INSERT OR REPLACE INTO pending_payments(tx_ref, tg_id, plan_code, created_at) VALUES(?,?,?,?)",
            (tx_ref, tg_id, plan_code, int(time.time())),
        )


def get_pending(tx_ref: str):
    with conn() as c:
        return c.execute("SELECT * FROM pending_payments WHERE tx_ref=?", (tx_ref,)).fetchone()


def activate_subscription(tx_ref: str, tg_id: int, plan_code: str, daily_limit: int, duration_days: int):
    now = int(time.time())
    end = now + duration_days * 86400
    with conn() as c:
        c.execute("UPDATE subscriptions SET active=0 WHERE tg_id=? AND active=1", (tg_id,))
        c.execute(
            "INSERT OR IGNORE INTO subscriptions(tg_id, plan_code, daily_limit, start_ts, end_ts, active, tx_ref)"
            " VALUES(?,?,?,?,?,1,?)",
            (tg_id, plan_code, daily_limit, now, end, tx_ref),
        )
        c.execute("DELETE FROM pending_payments WHERE tx_ref=?", (tx_ref,))


def active_subscription(tg_id: int):
    now = int(time.time())
    with conn() as c:
        return c.execute(
            "SELECT * FROM subscriptions WHERE tg_id=? AND active=1 AND end_ts > ? ORDER BY id DESC LIMIT 1",
            (tg_id, now),
        ).fetchone()


# ---------------- usage ----------------
def _today_key() -> str:
    return time.strftime("%Y-%m-%d", time.gmtime())


def get_today_sent(tg_id: int) -> int:
    with conn() as c:
        row = c.execute(
            "SELECT sent FROM daily_usage WHERE tg_id=? AND day=?",
            (tg_id, _today_key()),
        ).fetchone()
        return row["sent"] if row else 0


def add_today_sent(tg_id: int, n: int):
    day = _today_key()
    with conn() as c:
        c.execute(
            "INSERT INTO daily_usage(tg_id, day, sent) VALUES(?,?,?) "
            "ON CONFLICT(tg_id, day) DO UPDATE SET sent = sent + excluded.sent",
            (tg_id, day, n),
        )
