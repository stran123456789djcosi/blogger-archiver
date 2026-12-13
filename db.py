"""SQLite 索引：bloggers / posts / media。

状态流转：
  posts.status: fetched -> downloaded -> uploaded
  media.status: pending -> downloaded -> uploaded（失败记 failed）
本地只保留索引；媒体文件上传 Telegram 成功后删除，见 DESIGN.md。
"""
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA_DIR = ROOT / "data"
DOWNLOADS_DIR = ROOT / "downloads"
INDEX_DB = DATA_DIR / "index.db"
ACCOUNTS_DB = DATA_DIR / "accounts.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS bloggers (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    username      TEXT UNIQUE NOT NULL,
    user_id       TEXT,
    display_name  TEXT,
    first_seen_at TEXT,
    last_fetch_at TEXT
);
CREATE TABLE IF NOT EXISTS posts (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    tweet_id      TEXT UNIQUE NOT NULL,
    blogger_id    INTEGER NOT NULL REFERENCES bloggers(id),
    author        TEXT,
    is_retweet    INTEGER NOT NULL DEFAULT 0,
    orig_author   TEXT,
    orig_tweet_id TEXT,
    created_at    TEXT,
    text          TEXT,
    like_count    INTEGER,
    retweet_count INTEGER,
    reply_count   INTEGER,
    quote_count   INTEGER,
    view_count    INTEGER,
    url           TEXT,
    status        TEXT NOT NULL DEFAULT 'fetched',
    fetched_at    TEXT
);
CREATE TABLE IF NOT EXISTS media (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    post_id    INTEGER NOT NULL REFERENCES posts(id),
    tweet_id   TEXT NOT NULL,
    seq        INTEGER NOT NULL,
    type       TEXT NOT NULL,           -- photo / video / animated
    source_url TEXT NOT NULL,           -- 原图 / 最高码率变体 URL
    local_path TEXT,
    file_size  INTEGER,
    status     TEXT NOT NULL DEFAULT 'pending',
    UNIQUE (tweet_id, seq)
);
CREATE INDEX IF NOT EXISTS idx_posts_blogger ON posts(blogger_id, created_at);
CREATE INDEX IF NOT EXISTS idx_media_status ON media(status);
"""


def connect() -> sqlite3.Connection:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(INDEX_DB)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA)
    return conn


def upsert_blogger(conn, username: str, user_id: str | None, display_name: str | None, now: str) -> int:
    conn.execute(
        """INSERT INTO bloggers (username, user_id, display_name, first_seen_at)
           VALUES (?, ?, ?, ?)
           ON CONFLICT(username) DO UPDATE SET
             user_id = COALESCE(excluded.user_id, bloggers.user_id),
             display_name = COALESCE(excluded.display_name, bloggers.display_name)""",
        (username, user_id, display_name, now),
    )
    conn.commit()
    return conn.execute("SELECT id FROM bloggers WHERE username = ?", (username,)).fetchone()[0]


def touch_blogger_fetch(conn, blogger_id: int, now: str) -> None:
    conn.execute("UPDATE bloggers SET last_fetch_at = ? WHERE id = ?", (now, blogger_id))
    conn.commit()


def post_exists(conn, tweet_id: str) -> bool:
    return conn.execute("SELECT 1 FROM posts WHERE tweet_id = ?", (tweet_id,)).fetchone() is not None


def insert_post(conn, blogger_id: int, rec: dict, media_items: list[dict], now: str) -> bool:
    """插入一条帖子及其媒体行；tweet_id 已存在则跳过，返回是否为新增。"""
    if post_exists(conn, rec["tweet_id"]):
        return False
    cur = conn.execute(
        """INSERT INTO posts (tweet_id, blogger_id, author, is_retweet, orig_author,
                              orig_tweet_id, created_at, text, like_count, retweet_count,
                              reply_count, quote_count, view_count, url, status, fetched_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'fetched', ?)""",
        (
            rec["tweet_id"], blogger_id, rec["author"], int(rec["is_retweet"]),
            rec["orig_author"], rec["orig_tweet_id"], rec["created_at"], rec["text"],
            rec["like_count"], rec["retweet_count"], rec["reply_count"],
            rec["quote_count"], rec["view_count"], rec["url"], now,
        ),
    )
    post_id = cur.lastrowid
    for m in media_items:
        conn.execute(
            "INSERT OR IGNORE INTO media (post_id, tweet_id, seq, type, source_url) VALUES (?, ?, ?, ?, ?)",
            (post_id, rec["tweet_id"], m["seq"], m["type"], m["url"]),
        )
    conn.commit()
    return True


def count_posts(conn, blogger_id: int) -> int:
    return conn.execute("SELECT COUNT(*) FROM posts WHERE blogger_id = ?", (blogger_id,)).fetchone()[0]
