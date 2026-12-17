"""SQLite (WAL mode) persistent database and index schema for novel_reader."""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator


SCHEMA_VERSION = 2
VALID_READING_STATUSES = {"unread", "reading", "finished", "dropped"}


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_tag_category(tag_name: str) -> tuple[str, str]:
    """Normalize tag name and extract optional category prefix (e.g. '题材:科幻' -> ('题材:科幻', '题材'))."""
    cleaned = tag_name.strip()
    if "：" in cleaned and ":" not in cleaned:
        prefix, rest = cleaned.split("：", 1)
        if prefix.strip() and rest.strip():
            cleaned = f"{prefix.strip()}:{rest.strip()}"
    if ":" in cleaned:
        prefix, rest = cleaned.split(":", 1)
        prefix = prefix.strip()
        rest = rest.strip()
        if prefix and rest:
            return f"{prefix}:{rest}", prefix
    return cleaned, ""


class Database:
    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)

    def connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=15.0, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        conn.execute("PRAGMA busy_timeout=8000;")
        conn.execute("PRAGMA temp_store=MEMORY;")
        conn.execute("PRAGMA cache_size=-4000;")  # Cap SQLite page cache around ~4MB
        return conn

    @contextmanager
    def session(self) -> Iterator[sqlite3.Connection]:
        conn = self.connect()
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def init_schema(self) -> None:
        """Create or upgrade schema non-destructively so container upgrades retain 100% of user data."""
        with self.session() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS books (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    content_hash TEXT NOT NULL,
                    rel_path TEXT NOT NULL UNIQUE,
                    filename TEXT NOT NULL,
                    ext TEXT NOT NULL,
                    title TEXT NOT NULL,
                    title_custom INTEGER NOT NULL DEFAULT 0,
                    title_norm TEXT NOT NULL,
                    author TEXT NOT NULL DEFAULT '',
                    author_custom INTEGER NOT NULL DEFAULT 0,
                    author_norm TEXT NOT NULL DEFAULT '',
                    filename_norm TEXT NOT NULL DEFAULT '',
                    folder_norm TEXT NOT NULL DEFAULT '',
                    file_size INTEGER NOT NULL DEFAULT 0,
                    mtime_ns INTEGER NOT NULL DEFAULT 0,
                    chapter_count INTEGER NOT NULL DEFAULT 0,
                    organized INTEGER NOT NULL DEFAULT 0,
                    reading_status TEXT NOT NULL DEFAULT 'unread',
                    rating INTEGER NOT NULL DEFAULT 0,
                    is_favorite INTEGER NOT NULL DEFAULT 0,
                    is_missing INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    last_read_at TEXT
                );

                -- Core query indices: fingerprint, organize_status (organized), read_status (reading_status), format, path
                CREATE INDEX IF NOT EXISTS idx_books_content_hash ON books(content_hash);
                CREATE INDEX IF NOT EXISTS idx_books_organized ON books(organized);
                CREATE INDEX IF NOT EXISTS idx_books_reading_status ON books(reading_status);
                CREATE INDEX IF NOT EXISTS idx_books_ext ON books(ext);
                CREATE INDEX IF NOT EXISTS idx_books_is_missing ON books(is_missing);
                CREATE INDEX IF NOT EXISTS idx_books_last_read_at ON books(last_read_at DESC);
                CREATE INDEX IF NOT EXISTS idx_books_filter_combo ON books(is_missing, organized, reading_status, ext);

                CREATE TABLE IF NOT EXISTS tags (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL UNIQUE,
                    name_norm TEXT NOT NULL,
                    category TEXT NOT NULL DEFAULT '',
                    color TEXT NOT NULL DEFAULT '',
                    use_count INTEGER NOT NULL DEFAULT 0,
                    last_used_at TEXT,
                    created_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_tags_name_norm ON tags(name_norm);
                CREATE INDEX IF NOT EXISTS idx_tags_category ON tags(category);

                CREATE TABLE IF NOT EXISTS book_tags (
                    book_id INTEGER NOT NULL REFERENCES books(id) ON DELETE CASCADE,
                    tag_id INTEGER NOT NULL REFERENCES tags(id) ON DELETE CASCADE,
                    created_at TEXT NOT NULL,
                    PRIMARY KEY (book_id, tag_id)
                );

                CREATE INDEX IF NOT EXISTS idx_book_tags_tag_book ON book_tags(tag_id, book_id);

                CREATE TABLE IF NOT EXISTS reading_progress (
                    book_id INTEGER PRIMARY KEY REFERENCES books(id) ON DELETE CASCADE,
                    chapter_index INTEGER NOT NULL DEFAULT 0,
                    chapter_title TEXT NOT NULL DEFAULT '',
                    position_ratio REAL NOT NULL DEFAULT 0.0,
                    paragraph_index INTEGER NOT NULL DEFAULT 0,
                    overall_percent REAL NOT NULL DEFAULT 0.0,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS bookmarks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    book_id INTEGER NOT NULL REFERENCES books(id) ON DELETE CASCADE,
                    chapter_index INTEGER NOT NULL,
                    chapter_title TEXT NOT NULL DEFAULT '',
                    paragraph_index INTEGER NOT NULL DEFAULT 0,
                    position_ratio REAL NOT NULL DEFAULT 0.0,
                    excerpt TEXT NOT NULL DEFAULT '',
                    note TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_bookmarks_book_created ON bookmarks(book_id, created_at DESC);

                -- Persistent SQLite chapter & file byte-offset index (survives container upgrades without re-parsing)
                CREATE TABLE IF NOT EXISTS chapter_indices (
                    book_id INTEGER PRIMARY KEY REFERENCES books(id) ON DELETE CASCADE,
                    parser_version INTEGER NOT NULL,
                    source_size INTEGER NOT NULL,
                    source_mtime_ns INTEGER NOT NULL,
                    source_kind TEXT NOT NULL,
                    encoding TEXT NOT NULL,
                    chapter_count INTEGER NOT NULL,
                    chapters_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                """
            )
            conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION};")


def row_to_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if row is None:
        return None
    return dict(row)
