"""SQLite (WAL mode) persistent database, indices, triggers, and non-destructive schema migrations."""

from __future__ import annotations

import re
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from app.converter import normalize_search_text
from app.pixiv_metadata import iter_pixiv_backfill_updates


SCHEMA_VERSION = 7
VALID_READING_STATUSES = {"unread", "reading", "finished", "dropped"}
_SPACE_RE = re.compile(r"\s+")


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_tag_category(tag_name: str) -> tuple[str, str]:
    """Normalize tag whitespace/colon/leading-# and extract optional category prefix."""
    cleaned = _SPACE_RE.sub(" ", tag_name.strip())
    if cleaned.startswith("#"):
        cleaned = cleaned.lstrip("#").strip()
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


def canonical_tag_key(tag_name: str) -> str:
    """Return case-insensitive & Simplified/Traditional canonical key for tag deduplication and matching."""
    parsed_name, _ = parse_tag_category(tag_name)
    return normalize_search_text(parsed_name)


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
        conn.execute("PRAGMA cache_size=-4000;")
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
        """Create or upgrade schema non-destructively, migrate columns, sync tag_count triggers, and dedup tags."""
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
                    tag_count INTEGER NOT NULL DEFAULT 0,
                    auto_tag_scanned INTEGER NOT NULL DEFAULT 0,
                    is_missing INTEGER NOT NULL DEFAULT 0,
                    is_excluded INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    last_read_at TEXT
                );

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

                CREATE TABLE IF NOT EXISTS exclude_rules (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    pattern TEXT NOT NULL UNIQUE COLLATE NOCASE,
                    rule_type TEXT NOT NULL DEFAULT 'auto',
                    note TEXT NOT NULL DEFAULT '',
                    enabled INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_exclude_rules_enabled ON exclude_rules(enabled);

                CREATE TABLE IF NOT EXISTS app_settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS tag_aliases (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    alias_name TEXT NOT NULL,
                    alias_norm TEXT NOT NULL UNIQUE,
                    target_tag_id INTEGER NOT NULL REFERENCES tags(id) ON DELETE CASCADE,
                    origin TEXT NOT NULL DEFAULT 'merge',
                    affected_books INTEGER NOT NULL DEFAULT 0,
                    migrated_links INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_tag_aliases_target ON tag_aliases(target_tag_id);
                """
            )

            # Non-destructive column migrations for older databases
            book_cols = {row["name"] for row in conn.execute("PRAGMA table_info(books)").fetchall()}
            if "is_excluded" not in book_cols:
                conn.execute("ALTER TABLE books ADD COLUMN is_excluded INTEGER NOT NULL DEFAULT 0;")
            added_tag_count_col = False
            if "tag_count" not in book_cols:
                conn.execute("ALTER TABLE books ADD COLUMN tag_count INTEGER NOT NULL DEFAULT 0;")
                added_tag_count_col = True
            if "auto_tag_scanned" not in book_cols:
                conn.execute("ALTER TABLE books ADD COLUMN auto_tag_scanned INTEGER NOT NULL DEFAULT 0;")

            self._consolidate_case_duplicate_tags(conn)

            # Triggers keep books.tag_count exact in O(1) so 15,000+ book untagged facet aggregation needs 0 subqueries
            conn.executescript(
                """
                CREATE TRIGGER IF NOT EXISTS trg_book_tags_ai
                AFTER INSERT ON book_tags
                BEGIN
                    UPDATE books SET tag_count = tag_count + 1 WHERE id = NEW.book_id;
                END;

                CREATE TRIGGER IF NOT EXISTS trg_book_tags_ad
                AFTER DELETE ON book_tags
                BEGIN
                    UPDATE books SET tag_count = MAX(0, tag_count - 1) WHERE id = OLD.book_id;
                END;

                CREATE INDEX IF NOT EXISTS idx_books_content_hash ON books(content_hash);
                CREATE INDEX IF NOT EXISTS idx_books_author_norm ON books(author_norm);
                CREATE INDEX IF NOT EXISTS idx_books_organized ON books(organized);
                CREATE INDEX IF NOT EXISTS idx_books_reading_status ON books(reading_status);
                CREATE INDEX IF NOT EXISTS idx_books_ext ON books(ext);
                CREATE INDEX IF NOT EXISTS idx_books_file_size ON books(file_size);
                CREATE INDEX IF NOT EXISTS idx_books_tag_count ON books(tag_count);
                CREATE INDEX IF NOT EXISTS idx_books_is_missing ON books(is_missing);
                CREATE INDEX IF NOT EXISTS idx_books_is_excluded ON books(is_excluded);
                CREATE INDEX IF NOT EXISTS idx_books_last_read_at ON books(last_read_at DESC);
                CREATE INDEX IF NOT EXISTS idx_books_active_filter
                    ON books(is_missing, is_excluded, organized, reading_status, ext, is_favorite, tag_count);
                """
            )

            current_ver = int(conn.execute("PRAGMA user_version;").fetchone()[0] or 0)
            if added_tag_count_col or current_ver < SCHEMA_VERSION:
                conn.execute(
                    """
                    UPDATE books
                    SET tag_count = (
                        SELECT COUNT(*) FROM book_tags bt WHERE bt.book_id = books.id
                    );
                    """
                )

            if current_ver < 7:
                self._backfill_pixiv_authors(conn)

            conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_tags_unique_norm ON tags(name_norm);")
            conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION};")

    @staticmethod
    def _backfill_pixiv_authors(conn: sqlite3.Connection) -> None:
        """Populate missing or misparsed authors for existing P站 / Pixiv books without touching manual edits."""
        cand_rows = conn.execute(
            """
            SELECT id, rel_path, filename, title, title_custom, author, author_custom
            FROM books
            WHERE author_custom = 0
              AND (LOWER(rel_path) LIKE '%p%站%' OR LOWER(rel_path) LIKE '%pixiv%')
            """
        ).fetchall()
        if not cand_rows:
            return
        updates = iter_pixiv_backfill_updates([dict(r) for r in cand_rows])
        if updates:
            conn.executemany(
                """
                UPDATE books
                SET title = ?, title_norm = ?, author = ?, author_norm = ?
                WHERE id = ? AND author_custom = 0
                """,
                updates,
            )

    @staticmethod
    def _consolidate_case_duplicate_tags(conn: sqlite3.Connection) -> None:
        """Merge any existing case-variant tags (e.g. 'SciFi' and 'scifi') while preserving all book associations."""
        rows = conn.execute(
            "SELECT id, name, name_norm, category, use_count, last_used_at FROM tags ORDER BY id ASC"
        ).fetchall()
        if not rows:
            return

        primary_by_canon: dict[str, dict[str, Any]] = {}
        for r in rows:
            tag_id = int(r["id"])
            parsed_name, parsed_cat = parse_tag_category(r["name"])
            canon = canonical_tag_key(parsed_name)
            if not canon:
                continue

            if canon not in primary_by_canon:
                primary_by_canon[canon] = {
                    "id": tag_id,
                    "name": parsed_name,
                    "category": parsed_cat,
                    "use_count": int(r["use_count"] or 0),
                    "last_used_at": r["last_used_at"] or "",
                }
                if r["name_norm"] != canon or r["category"] != parsed_cat or r["name"] != parsed_name:
                    conn.execute(
                        "UPDATE tags SET name = ?, name_norm = ?, category = ? WHERE id = ?",
                        (parsed_name, canon, parsed_cat, tag_id),
                    )
            else:
                primary = primary_by_canon[canon]
                primary_id = primary["id"]
                conn.execute(
                    """
                    INSERT OR IGNORE INTO book_tags (book_id, tag_id, created_at)
                    SELECT book_id, ?, created_at FROM book_tags WHERE tag_id = ?
                    """,
                    (primary_id, tag_id),
                )
                merged_use = primary["use_count"] + int(r["use_count"] or 0)
                merged_last = max(primary["last_used_at"], r["last_used_at"] or "")
                primary["use_count"] = merged_use
                primary["last_used_at"] = merged_last
                conn.execute(
                    "UPDATE tags SET use_count = ?, last_used_at = ? WHERE id = ?",
                    (merged_use, merged_last or None, primary_id),
                )
                conn.execute("DELETE FROM tags WHERE id = ?", (tag_id,))


def row_to_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if row is None:
        return None
    return dict(row)
