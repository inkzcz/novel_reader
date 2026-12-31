"""Repository layer for case-normalized tags, exclusion rules, multi-dimensional filtering, progress, and bookmarks."""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path
from typing import Any

from app.converter import normalize_search_text, to_simplified
from app.db import (
    VALID_READING_STATUSES,
    Database,
    canonical_tag_key,
    parse_tag_category,
    utc_now_iso,
)
from app.exclusions import ExclusionMatcher, normalize_exclude_pattern
from app.parser import SUPPORTED_EXTENSIONS
from app.tag_similarity import rank_similar_tags
from app.title_grouping import (
    _iter_delimiter_prefixes,
    extract_base_title_key,
    resolve_title_groups,
)


DUPLICATE_TAG_SYNC_SETTING_KEY = "duplicate_tag_sync_enabled"


class BookRepository:
    def __init__(self, db: Database) -> None:
        self.db = db

    def count_books(self) -> int:
        with self.db.session() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS cnt FROM books WHERE is_missing = 0 AND is_excluded = 0 AND file_size > 0"
            ).fetchone()
            return int(row["cnt"]) if row else 0

    @staticmethod
    def _empty_facets() -> dict[str, int]:
        return {
            "total": 0,
            "organized": 0,
            "unorganized": 0,
            "unread": 0,
            "reading": 0,
            "finished": 0,
            "dropped": 0,
            "txt_count": 0,
            "docx_count": 0,
            "doc_count": 0,
            "favorites": 0,
            "untagged": 0,
            "unauthored": 0,
        }

    def get_library_stats(self) -> dict[str, Any]:
        with self.db.session() as conn:
            row = conn.execute(
                """
                SELECT
                    SUM(CASE WHEN is_missing = 0 AND is_excluded = 0 AND file_size > 0 THEN 1 ELSE 0 END) AS total,
                    SUM(CASE WHEN is_missing = 0 AND is_excluded = 0 AND file_size > 0 AND organized = 1 THEN 1 ELSE 0 END) AS organized,
                    SUM(CASE WHEN is_missing = 0 AND is_excluded = 0 AND file_size > 0 AND organized = 0 THEN 1 ELSE 0 END) AS unorganized,
                    SUM(CASE WHEN is_missing = 0 AND is_excluded = 0 AND file_size > 0 AND reading_status = 'unread' THEN 1 ELSE 0 END) AS unread,
                    SUM(CASE WHEN is_missing = 0 AND is_excluded = 0 AND file_size > 0 AND reading_status = 'reading' THEN 1 ELSE 0 END) AS reading,
                    SUM(CASE WHEN is_missing = 0 AND is_excluded = 0 AND file_size > 0 AND reading_status = 'finished' THEN 1 ELSE 0 END) AS finished,
                    SUM(CASE WHEN is_missing = 0 AND is_excluded = 0 AND file_size > 0 AND reading_status = 'dropped' THEN 1 ELSE 0 END) AS dropped,
                    SUM(CASE WHEN is_missing = 0 AND is_excluded = 0 AND file_size > 0 AND is_favorite = 1 THEN 1 ELSE 0 END) AS favorites,
                    SUM(CASE WHEN is_missing = 0 AND is_excluded = 0 AND file_size > 0 AND ext = '.txt' THEN 1 ELSE 0 END) AS txt_count,
                    SUM(CASE WHEN is_missing = 0 AND is_excluded = 0 AND file_size > 0 AND ext = '.docx' THEN 1 ELSE 0 END) AS docx_count,
                    SUM(CASE WHEN is_missing = 0 AND is_excluded = 0 AND file_size > 0 AND ext = '.doc' THEN 1 ELSE 0 END) AS doc_count,
                    SUM(CASE WHEN is_missing = 0 AND is_excluded = 0 AND file_size > 0 AND tag_count = 0 THEN 1 ELSE 0 END) AS untagged,
                    SUM(CASE WHEN is_missing = 0 AND is_excluded = 0 AND file_size > 0 AND author_norm = '' THEN 1 ELSE 0 END) AS unauthored,
                    SUM(CASE WHEN is_missing = 1 AND is_excluded = 0 AND file_size > 0 THEN 1 ELSE 0 END) AS missing,
                    SUM(CASE WHEN is_excluded = 1 THEN 1 ELSE 0 END) AS excluded,
                    SUM(CASE WHEN file_size <= 0 THEN 1 ELSE 0 END) AS empty_count
                FROM books
                """
            ).fetchone()

            tag_row = conn.execute("SELECT COUNT(*) AS cnt FROM tags").fetchone()
            tag_alias_row = conn.execute("SELECT COUNT(*) AS cnt FROM tag_aliases").fetchone()
            excl_rule_row = conn.execute(
                "SELECT COUNT(*) AS cnt FROM exclude_rules WHERE enabled = 1"
            ).fetchone()

        return {
            "total": int(row["total"] or 0),
            "organized": int(row["organized"] or 0),
            "unorganized": int(row["unorganized"] or 0),
            "unread": int(row["unread"] or 0),
            "reading": int(row["reading"] or 0),
            "finished": int(row["finished"] or 0),
            "dropped": int(row["dropped"] or 0),
            "favorites": int(row["favorites"] or 0),
            "txt_count": int(row["txt_count"] or 0),
            "docx_count": int(row["docx_count"] or 0),
            "doc_count": int(row["doc_count"] or 0),
            "missing": int(row["missing"] or 0),
            "excluded": int(row["excluded"] or 0),
            "empty_count": int(row["empty_count"] or 0),
            "untagged": int(row["untagged"] or 0),
            "unauthored": int(row["unauthored"] or 0),
            "tag_count": int(tag_row["cnt"] or 0),
            "tag_alias_count": int(tag_alias_row["cnt"] or 0),
            "exclude_rule_count": int(excl_rule_row["cnt"] or 0),
        }

    def purge_missing_books(self, cache_dir: Path | None = None) -> int:
        with self.db.session() as conn:
            rows = conn.execute("SELECT id FROM books WHERE is_missing = 1").fetchall()
            ids = [int(r["id"]) for r in rows]
            cur = conn.execute("DELETE FROM books WHERE is_missing = 1")
            removed = cur.rowcount

        self._remove_cached_files(cache_dir, ids)
        return removed

    def purge_empty_books(self, cache_dir: Path | None = None) -> int:
        """Remove 0B / empty-content index records from SQLite without touching disk source files."""
        with self.db.session() as conn:
            rows = conn.execute("SELECT id FROM books WHERE file_size <= 0").fetchall()
            ids = [int(r["id"]) for r in rows]
            cur = conn.execute("DELETE FROM books WHERE file_size <= 0")
            removed = cur.rowcount

        self._remove_cached_files(cache_dir, ids)
        return removed

    @staticmethod
    def _remove_cached_files(cache_dir: Path | None, book_ids: list[int]) -> None:
        if cache_dir is None or not book_ids:
            return
        for bid in book_ids:
            cached_file = cache_dir / f"book_{bid}.content.txt"
            if cached_file.exists():
                try:
                    cached_file.unlink()
                except OSError:
                    pass

    # --- Selective Folder / File Exclusion Rules ---

    def list_exclude_rules(self) -> dict[str, Any]:
        with self.db.session() as conn:
            rule_rows = conn.execute(
                "SELECT id, pattern, rule_type, note, enabled, created_at FROM exclude_rules ORDER BY id DESC"
            ).fetchall()
            book_rows = conn.execute("SELECT id, rel_path, is_excluded FROM books").fetchall()

        all_paths = [r["rel_path"] for r in book_rows]
        excluded_book_count = sum(1 for r in book_rows if int(r["is_excluded"] or 0) == 1)

        items: list[dict[str, Any]] = []
        for r in rule_rows:
            d = dict(r)
            d["enabled"] = bool(d["enabled"])
            single_matcher = ExclusionMatcher([{**d, "enabled": True}])
            d["matched_count"] = sum(1 for rp in all_paths if single_matcher.is_file_excluded(rp))
            items.append(d)

        return {
            "items": items,
            "excluded_book_count": excluded_book_count,
        }

    def create_exclude_rule(
        self,
        *,
        pattern: str,
        rule_type: str = "auto",
        note: str = "",
        apply_now: bool = True,
        purge: bool = False,
        cache_dir: Path | None = None,
    ) -> dict[str, Any]:
        norm_pattern, resolved_type = normalize_exclude_pattern(pattern, rule_type=rule_type)
        clean_note = note.strip()[:120]
        now = utc_now_iso()

        with self.db.session() as conn:
            existing = conn.execute(
                "SELECT * FROM exclude_rules WHERE LOWER(pattern) = LOWER(?) LIMIT 1",
                (norm_pattern,),
            ).fetchone()
            if existing is not None:
                rule_id = int(existing["id"])
                conn.execute(
                    """
                    UPDATE exclude_rules
                    SET pattern = ?, rule_type = ?, note = CASE WHEN ? != '' THEN ? ELSE note END, enabled = 1
                    WHERE id = ?
                    """,
                    (norm_pattern, resolved_type, clean_note, clean_note, rule_id),
                )
            else:
                cur = conn.execute(
                    """
                    INSERT INTO exclude_rules (pattern, rule_type, note, enabled, created_at)
                    VALUES (?, ?, ?, 1, ?)
                    """,
                    (norm_pattern, resolved_type, clean_note, now),
                )
                rule_id = int(cur.lastrowid)

            row = conn.execute("SELECT * FROM exclude_rules WHERE id = ?", (rule_id,)).fetchone()
            rule_dict = dict(row)
            rule_dict["enabled"] = bool(rule_dict["enabled"])

        apply_summary = None
        if apply_now or purge:
            apply_summary = self.apply_exclude_rules(purge=purge, cache_dir=cache_dir)

        return {"rule": rule_dict, "applied": apply_summary}

    def update_exclude_rule(
        self,
        rule_id: int,
        *,
        pattern: str | None = None,
        rule_type: str | None = None,
        note: str | None = None,
        enabled: bool | None = None,
        apply_now: bool = True,
        cache_dir: Path | None = None,
    ) -> dict[str, Any] | None:
        with self.db.session() as conn:
            existing = conn.execute("SELECT * FROM exclude_rules WHERE id = ?", (rule_id,)).fetchone()
            if existing is None:
                return None

            next_pattern = existing["pattern"]
            next_type = existing["rule_type"]
            if pattern is not None:
                next_pattern, next_type = normalize_exclude_pattern(
                    pattern,
                    rule_type=rule_type or existing["rule_type"] or "auto",
                )
                dup = conn.execute(
                    "SELECT id FROM exclude_rules WHERE LOWER(pattern) = LOWER(?) AND id != ?",
                    (next_pattern, rule_id),
                ).fetchone()
                if dup is not None:
                    raise ValueError(f"已存在相同的排除规则：{next_pattern}")
            elif rule_type is not None:
                next_pattern, next_type = normalize_exclude_pattern(existing["pattern"], rule_type=rule_type)

            next_note = note.strip()[:120] if note is not None else existing["note"]
            next_enabled = (1 if enabled else 0) if enabled is not None else int(existing["enabled"])

            conn.execute(
                """
                UPDATE exclude_rules
                SET pattern = ?, rule_type = ?, note = ?, enabled = ?
                WHERE id = ?
                """,
                (next_pattern, next_type, next_note, next_enabled, rule_id),
            )
            row = conn.execute("SELECT * FROM exclude_rules WHERE id = ?", (rule_id,)).fetchone()
            rule_dict = dict(row)
            rule_dict["enabled"] = bool(rule_dict["enabled"])

        apply_summary = self.apply_exclude_rules(purge=False, cache_dir=cache_dir) if apply_now else None
        return {"rule": rule_dict, "applied": apply_summary}

    def delete_exclude_rule(
        self,
        rule_id: int,
        *,
        apply_now: bool = True,
        cache_dir: Path | None = None,
    ) -> dict[str, Any] | None:
        with self.db.session() as conn:
            cur = conn.execute("DELETE FROM exclude_rules WHERE id = ?", (rule_id,))
            if cur.rowcount == 0:
                return None

        apply_summary = self.apply_exclude_rules(purge=False, cache_dir=cache_dir) if apply_now else None
        return {"deleted": True, "applied": apply_summary}

    def apply_exclude_rules(
        self,
        *,
        purge: bool = False,
        cache_dir: Path | None = None,
    ) -> dict[str, Any]:
        """Apply enabled exclusion rules to indexed SQLite records without touching disk source files."""
        now = utc_now_iso()
        newly_hidden = 0
        restored = 0
        purged_ids: list[int] = []

        with self.db.session() as conn:
            active_rules = [
                dict(r)
                for r in conn.execute(
                    "SELECT id, pattern, rule_type, enabled FROM exclude_rules WHERE enabled = 1"
                ).fetchall()
            ]
            matcher = ExclusionMatcher(active_rules)

            books = conn.execute("SELECT id, rel_path, is_excluded FROM books").fetchall()
            for b in books:
                bid = int(b["id"])
                currently_excluded = int(b["is_excluded"] or 0) == 1
                should_exclude = matcher.is_file_excluded(b["rel_path"])

                if should_exclude:
                    if purge:
                        purged_ids.append(bid)
                    elif not currently_excluded:
                        conn.execute(
                            "UPDATE books SET is_excluded = 1, updated_at = ? WHERE id = ?",
                            (now, bid),
                        )
                        newly_hidden += 1
                elif currently_excluded:
                    conn.execute(
                        "UPDATE books SET is_excluded = 0, updated_at = ? WHERE id = ?",
                        (now, bid),
                    )
                    restored += 1

            if purge and purged_ids:
                placeholders = ",".join("?" for _ in purged_ids)
                conn.execute(f"DELETE FROM books WHERE id IN ({placeholders})", purged_ids)

            remaining_excluded = int(
                conn.execute("SELECT COUNT(*) AS cnt FROM books WHERE is_excluded = 1").fetchone()["cnt"] or 0
            )

        if purged_ids:
            self._remove_cached_files(cache_dir, purged_ids)

        return {
            "newly_hidden": newly_hidden,
            "restored": restored,
            "purged": len(purged_ids),
            "total_excluded": remaining_excluded,
        }

    def list_library_folders(self, novels_dir: Path, max_items: int = 60) -> list[dict[str, Any]]:
        """Discover 1-2 level subfolders under novels_dir for convenient one-click folder exclusion."""
        if not novels_dir.exists():
            return []

        with self.db.session() as conn:
            active_rules = [
                dict(r)
                for r in conn.execute(
                    "SELECT id, pattern, rule_type, enabled FROM exclude_rules WHERE enabled = 1"
                ).fetchall()
            ]
        matcher = ExclusionMatcher(active_rules)

        root = novels_dir.resolve()
        folders: list[dict[str, Any]] = []

        try:
            top_entries = sorted(os.scandir(root), key=lambda e: e.name.casefold())
        except OSError:
            return []

        for entry in top_entries:
            if not entry.is_dir(follow_symlinks=False) or entry.name.startswith("."):
                continue
            rel1 = entry.name
            folders.append(
                {
                    "path": f"{rel1}/",
                    "depth": 1,
                    "excluded": matcher.is_dir_excluded(rel1),
                }
            )
            if len(folders) >= max_items:
                break
            try:
                sub_entries = sorted(os.scandir(entry.path), key=lambda e: e.name.casefold())
            except OSError:
                continue
            for sub in sub_entries:
                if not sub.is_dir(follow_symlinks=False) or sub.name.startswith("."):
                    continue
                rel2 = f"{rel1}/{sub.name}"
                folders.append(
                    {
                        "path": f"{rel2}/",
                        "depth": 2,
                        "excluded": matcher.is_dir_excluded(rel2),
                    }
                )
                if len(folders) >= max_items:
                    break
            if len(folders) >= max_items:
                break

        return folders

    # --- Authors, Tags & Bookshelf Queries ---

    def list_authors(
        self,
        q: str = "",
        *,
        simplified: bool = False,
        opencc_mode: str = "tw2sp",
        limit: int = 0,
    ) -> list[dict[str, Any]]:
        """Return distinct existing non-empty authors across active books for quick selection and filtering."""
        safe_limit = 5000 if (limit is None or int(limit) <= 0) else max(1, min(5000, int(limit)))
        q_stripped = q.strip()
        params: list[Any] = []
        extra_where = ""
        if q_stripped:
            q_norm = normalize_search_text(q_stripped)
            extra_where = "AND (b.author_norm LIKE ? OR LOWER(b.author) LIKE LOWER(?))"
            params.extend([f"%{q_norm}%", f"%{q_stripped}%"])

        with self.db.session() as conn:
            rows = conn.execute(
                f"""
                SELECT
                    TRIM(b.author) AS name,
                    CASE WHEN b.author_norm != '' THEN b.author_norm ELSE LOWER(TRIM(b.author)) END AS norm_key,
                    COUNT(*) AS book_count,
                    MAX(b.updated_at) AS last_used_at
                FROM books b
                WHERE b.is_missing = 0
                  AND b.is_excluded = 0
                  AND b.file_size > 0
                  AND TRIM(b.author) != ''
                  {extra_where}
                GROUP BY norm_key
                ORDER BY book_count DESC, last_used_at DESC, norm_key ASC
                LIMIT ?
                """,
                [*params, safe_limit],
            ).fetchall()

        items: list[dict[str, Any]] = []
        for r in rows:
            raw_name = r["name"]
            items.append(
                {
                    "name": raw_name,
                    "display_name": to_simplified(raw_name, opencc_mode) if simplified else raw_name,
                    "author_norm": r["norm_key"],
                    "book_count": int(r["book_count"] or 0),
                    "last_used_at": r["last_used_at"],
                }
            )
        return items

    @staticmethod
    def _compute_active_tag_counts_in_conn(conn: sqlite3.Connection) -> dict[int, int]:
        """Compute active book_count per tag via covering index scan without full books table join."""
        total_rows = conn.execute(
            "SELECT tag_id, COUNT(*) AS cnt FROM book_tags GROUP BY tag_id"
        ).fetchall()
        counts: dict[int, int] = {int(r["tag_id"]): int(r["cnt"]) for r in total_rows}
        if not counts:
            return counts

        has_inactive = (
            conn.execute(
                "SELECT 1 FROM books WHERE is_missing = 1 OR is_excluded = 1 OR file_size <= 0 LIMIT 1"
            ).fetchone()
            is not None
        )
        if has_inactive:
            bad_rows = conn.execute(
                """
                SELECT bt.tag_id, COUNT(*) AS bad_cnt
                FROM books b
                CROSS JOIN book_tags bt ON bt.book_id = b.id
                WHERE b.is_missing = 1 OR b.is_excluded = 1 OR b.file_size <= 0
                GROUP BY bt.tag_id
                """
            ).fetchall()
            for r in bad_rows:
                tid = int(r["tag_id"])
                rem = counts.get(tid, 0) - int(r["bad_cnt"])
                if rem > 0:
                    counts[tid] = rem
                else:
                    counts.pop(tid, None)
        return counts

    def list_tags(
        self,
        q: str = "",
        simplified: bool = False,
        opencc_mode: str = "tw2sp",
        *,
        sort: str = "popular",
        limit: int = 0,
    ) -> list[dict[str, Any]]:
        q_stripped = q.strip()
        q_norm = canonical_tag_key(q_stripped)
        params: list[Any] = []
        where_sql = ""
        if q_norm:
            where_sql = "WHERE (t.name_norm LIKE ? OR LOWER(t.name) LIKE LOWER(?))"
            params.extend([f"%{q_norm}%", f"%{q_stripped}%"])

        with self.db.session() as conn:
            active_counts = self._compute_active_tag_counts_in_conn(conn)
            rows = conn.execute(
                f"""
                SELECT
                    t.id,
                    t.name,
                    t.name_norm,
                    t.category,
                    t.color,
                    t.use_count,
                    t.last_used_at,
                    t.created_at
                FROM tags t
                {where_sql}
                """,
                params,
            ).fetchall()

        result: list[dict[str, Any]] = []
        for r in rows:
            tid = int(r["id"])
            name = r["name"]
            result.append(
                {
                    "id": tid,
                    "name": name,
                    "name_norm": r["name_norm"],
                    "category": r["category"],
                    "color": r["color"],
                    "use_count": int(r["use_count"] or 0),
                    "last_used_at": r["last_used_at"],
                    "created_at": r["created_at"],
                    "book_count": active_counts.get(tid, 0),
                    "display_name": to_simplified(name, opencc_mode) if simplified else name,
                }
            )

        if sort == "name":
            result.sort(key=lambda x: x["name_norm"])
        elif sort == "recent":
            result.sort(key=lambda x: (x["last_used_at"] or "", x["book_count"], x["use_count"]), reverse=True)
        elif sort == "category":
            result.sort(
                key=lambda x: (
                    0 if x["category"] else 1,
                    x["category"],
                    -x["book_count"],
                    x["name_norm"],
                )
            )
        else:
            # Default 'popular': highest active book_count first so core tags surface immediately on 5,000+ tag libraries
            result.sort(
                key=lambda x: (
                    -x["book_count"],
                    -x["use_count"],
                    0 if x["category"] else 1,
                    x["name_norm"],
                )
            )

        if limit and limit > 0:
            return result[: max(1, int(limit))]
        return result

    def find_similar_tags(
        self,
        tag_id: int,
        *,
        limit: int = 24,
        simplified: bool = False,
        opencc_mode: str = "tw2sp",
    ) -> dict[str, Any] | None:
        """Recommend tags similar to tag_id by stem, synonyms, edit/char overlap, and book co-occurrence."""
        all_tags = self.list_tags(simplified=simplified, opencc_mode=opencc_mode, sort="popular")
        target = next((t for t in all_tags if int(t["id"]) == int(tag_id)), None)
        if target is None:
            return None

        with self.db.session() as conn:
            co_rows = conn.execute(
                """
                SELECT bt2.tag_id, COUNT(*) AS shared_cnt
                FROM book_tags bt1
                JOIN book_tags bt2 ON bt1.book_id = bt2.book_id
                JOIN books b ON b.id = bt1.book_id
                WHERE bt1.tag_id = ?
                  AND bt2.tag_id != ?
                  AND b.is_missing = 0
                  AND b.is_excluded = 0
                  AND b.file_size > 0
                GROUP BY bt2.tag_id
                """,
                (int(tag_id), int(tag_id)),
            ).fetchall()

        co_map = {int(r["tag_id"]): int(r["shared_cnt"]) for r in co_rows}
        items = rank_similar_tags(
            target,
            all_tags,
            cooccurrence_counts=co_map,
            limit=limit,
        )
        return {
            "target_tag": target,
            "items": items,
            "total": len(items),
        }

    def purge_unused_tags(self) -> int:
        """Delete tags that are not linked to any active/existing book."""
        with self.db.session() as conn:
            cur = conn.execute(
                """
                DELETE FROM tags
                WHERE NOT EXISTS (
                    SELECT 1
                    FROM book_tags bt
                    JOIN books b ON b.id = bt.book_id
                    WHERE bt.tag_id = tags.id
                      AND b.is_missing = 0
                      AND b.is_excluded = 0
                      AND b.file_size > 0
                )
                """
            )
            return int(cur.rowcount or 0)

    # --- Similar / Duplicate Base-Title Automatic Tag Synchronization ---

    @staticmethod
    def is_duplicate_tag_sync_enabled_in_conn(conn: sqlite3.Connection) -> bool:
        row = conn.execute(
            "SELECT value FROM app_settings WHERE key = ? LIMIT 1",
            (DUPLICATE_TAG_SYNC_SETTING_KEY,),
        ).fetchone()
        if row is None:
            return True
        return str(row["value"]).strip().lower() not in {"0", "false", "off", "no"}

    def is_duplicate_tag_sync_enabled(self) -> bool:
        with self.db.session() as conn:
            return self.is_duplicate_tag_sync_enabled_in_conn(conn)

    def set_duplicate_tag_sync_enabled(self, enabled: bool) -> bool:
        now = utc_now_iso()
        val = "true" if enabled else "false"
        with self.db.session() as conn:
            conn.execute(
                """
                INSERT INTO app_settings (key, value, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
                """,
                (DUPLICATE_TAG_SYNC_SETTING_KEY, val, now),
            )
        return bool(enabled)

    @staticmethod
    def _find_active_sibling_ids_in_conn(
        conn: sqlite3.Connection,
        seed_book_ids: set[int],
    ) -> set[int]:
        """Return active sibling book IDs sharing the same base-title group as any seed book (excluding seeds)."""
        if not seed_book_ids:
            return set()

        seed_list = sorted(int(x) for x in seed_book_ids if int(x) > 0)
        if not seed_list:
            return set()

        ph = ",".join("?" for _ in seed_list)
        seed_rows = conn.execute(
            f"SELECT id, title, author, author_norm FROM books WHERE id IN ({ph})",
            seed_list,
        ).fetchall()
        if not seed_rows:
            return set()

        anchor_stems: set[str] = set()
        for r in seed_rows:
            base_k = extract_base_title_key(r["title"])
            if not base_k:
                continue
            prefixes = _iter_delimiter_prefixes(base_k)
            shortest = prefixes[-1] if prefixes else base_k
            if shortest:
                anchor_stems.add(shortest)

        if not anchor_stems:
            return set()

        like_clauses = " OR ".join("title_norm LIKE ?" for _ in anchor_stems)
        like_params = [f"%{stem}%" for stem in sorted(anchor_stems)]

        cand_rows = conn.execute(
            f"""
            SELECT id, title, author, author_norm
            FROM books
            WHERE is_missing = 0
              AND is_excluded = 0
              AND file_size > 0
              AND ({like_clauses})
            """,
            like_params,
        ).fetchall()
        if len(cand_rows) <= 1:
            return set()

        author_rows = conn.execute(
            "SELECT DISTINCT author_norm FROM books WHERE author_norm != '' AND is_excluded = 0"
        ).fetchall()
        known_authors = {str(r["author_norm"]) for r in author_rows if r["author_norm"]}

        cand_dicts = [dict(r) for r in cand_rows]
        seed_id_set = set(seed_list)
        present_ids = {int(d["id"]) for d in cand_dicts}
        for sr in seed_rows:
            if int(sr["id"]) not in present_ids:
                cand_dicts.append(dict(sr))

        groups = resolve_title_groups(cand_dicts, known_author_norms=known_authors)
        siblings: set[int] = set()
        for grp in groups.values():
            grp_ids = {int(item["id"]) for item in grp}
            if grp_ids & seed_id_set:
                siblings.update(grp_ids - seed_id_set)

        active_cand_ids = {int(r["id"]) for r in cand_rows}
        return siblings & active_cand_ids

    @classmethod
    def sync_duplicate_book_tags_in_conn(
        cls,
        conn: sqlite3.Connection,
        *,
        include_missing_donors: bool = True,
        sync_missing_author: bool = True,
        dry_run: bool = False,
    ) -> dict[str, Any]:
        """Union tags (and fill empty authors) across books sharing a base title (e.g. 'A' & 'A_后缀')."""
        rows = conn.execute(
            """
            SELECT id, title, filename, author, author_custom, author_norm, tag_count, is_missing
            FROM books
            WHERE is_excluded = 0
              AND (file_size > 0 OR (is_missing = 1 AND ? = 1))
            ORDER BY is_missing ASC, id ASC
            """,
            (1 if include_missing_donors else 0,),
        ).fetchall()

        if len(rows) <= 1:
            return {
                "duplicate_groups": 0,
                "books_in_groups": 0,
                "synced_books": 0,
                "added_tag_links": 0,
                "filled_authors": 0,
                "sample_groups": [],
            }

        book_dicts = [dict(r) for r in rows]
        known_authors = {str(b["author_norm"]) for b in book_dicts if b.get("author_norm")}
        groups = resolve_title_groups(book_dicts, known_author_norms=known_authors)

        candidate_groups: list[tuple[str, list[dict[str, Any]], list[dict[str, Any]]]] = []
        multi_book_ids: list[int] = []

        for base_key, members in groups.items():
            if len(members) < 2:
                continue
            active_members = [m for m in members if int(m.get("is_missing") or 0) == 0]
            if not active_members:
                continue
            if len(active_members) < 2 and not any(
                int(m.get("tag_count") or 0) > 0 or str(m.get("author") or "").strip()
                for m in members
                if int(m.get("is_missing") or 0) == 1
            ):
                continue
            candidate_groups.append((base_key, members, active_members))
            for m in members:
                multi_book_ids.append(int(m["id"]))

        if not candidate_groups:
            return {
                "duplicate_groups": 0,
                "books_in_groups": 0,
                "synced_books": 0,
                "added_tag_links": 0,
                "filled_authors": 0,
                "sample_groups": [],
            }

        tags_by_book: dict[int, set[int]] = {bid: set() for bid in multi_book_ids}
        for start in range(0, len(multi_book_ids), 400):
            chunk = multi_book_ids[start : start + 400]
            ph = ",".join("?" for _ in chunk)
            bt_rows = conn.execute(
                f"SELECT book_id, tag_id FROM book_tags WHERE book_id IN ({ph})",
                chunk,
            ).fetchall()
            for r in bt_rows:
                tags_by_book.setdefault(int(r["book_id"]), set()).add(int(r["tag_id"]))

        now = utc_now_iso()
        synced_books = 0
        added_tag_links = 0
        filled_authors = 0
        tag_use_increments: dict[int, int] = {}
        sample_groups: list[dict[str, Any]] = []

        active_dup_groups = 0
        active_books_in_groups = 0

        for base_key, members, active_members in candidate_groups:
            if len(active_members) >= 2:
                active_dup_groups += 1
                active_books_in_groups += len(active_members)

            union_tids: set[int] = set()
            donor_author = ""
            for m in members:
                union_tids.update(tags_by_book.get(int(m["id"]), set()))
                m_author = str(m.get("author") or "").strip()
                if m_author and not donor_author:
                    donor_author = m_author

            group_pending = 0
            for act in active_members:
                bid = int(act["id"])
                curr_tids = tags_by_book.get(bid, set())
                missing_tids = sorted(union_tids - curr_tids)
                needs_author = bool(
                    sync_missing_author
                    and donor_author
                    and not int(act.get("author_custom") or 0)
                    and not str(act.get("author") or "").strip()
                )

                if missing_tids or needs_author:
                    synced_books += 1
                    group_pending += 1

                if missing_tids:
                    added_tag_links += len(missing_tids)
                    if not dry_run:
                        for tid in missing_tids:
                            cur = conn.execute(
                                "INSERT OR IGNORE INTO book_tags (book_id, tag_id, created_at) VALUES (?, ?, ?)",
                                (bid, tid, now),
                            )
                            if cur.rowcount > 0:
                                tag_use_increments[tid] = tag_use_increments.get(tid, 0) + 1
                        conn.execute("UPDATE books SET updated_at = ? WHERE id = ?", (now, bid))

                if needs_author:
                    filled_authors += 1
                    if not dry_run:
                        conn.execute(
                            "UPDATE books SET author = ?, author_norm = ?, updated_at = ? WHERE id = ?",
                            (donor_author, normalize_search_text(donor_author), now, bid),
                        )

            if len(active_members) >= 2 and len(sample_groups) < 12:
                sample_groups.append(
                    {
                        "base_key": base_key,
                        "book_count": len(active_members),
                        "titles": [str(a["title"]) for a in active_members[:4]],
                        "tag_count": len(union_tids),
                        "pending_books": group_pending if dry_run else 0,
                    }
                )

        if not dry_run and tag_use_increments:
            for tid, inc in tag_use_increments.items():
                conn.execute(
                    "UPDATE tags SET use_count = use_count + ?, last_used_at = ? WHERE id = ?",
                    (inc, now, tid),
                )

        return {
            "duplicate_groups": active_dup_groups,
            "books_in_groups": active_books_in_groups,
            "synced_books": synced_books,
            "added_tag_links": added_tag_links,
            "filled_authors": filled_authors,
            "sample_groups": sample_groups,
        }

    def get_duplicate_tag_sync_status(self) -> dict[str, Any]:
        with self.db.session() as conn:
            enabled = self.is_duplicate_tag_sync_enabled_in_conn(conn)
            preview = self.sync_duplicate_book_tags_in_conn(
                conn,
                include_missing_donors=True,
                sync_missing_author=True,
                dry_run=True,
            )
        return {
            "enabled": enabled,
            **preview,
        }

    def run_duplicate_tag_sync(self, *, enabled: bool | None = None) -> dict[str, Any]:
        now = utc_now_iso()
        with self.db.session() as conn:
            if enabled is not None:
                conn.execute(
                    """
                    INSERT INTO app_settings (key, value, updated_at)
                    VALUES (?, ?, ?)
                    ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
                    """,
                    (DUPLICATE_TAG_SYNC_SETTING_KEY, "true" if enabled else "false", now),
                )
            curr_enabled = self.is_duplicate_tag_sync_enabled_in_conn(conn)
            sync_result = self.sync_duplicate_book_tags_in_conn(
                conn,
                include_missing_donors=True,
                sync_missing_author=True,
                dry_run=False,
            )
        return {
            "enabled": curr_enabled,
            "sync": sync_result,
        }

    @staticmethod
    def _record_tag_alias_in_conn(
        conn: sqlite3.Connection,
        *,
        alias_name: str,
        alias_norm: str,
        target_tag_id: int,
        target_norm: str,
        origin: str = "merge",
        affected_books: int = 0,
        migrated_links: int = 0,
        now: str,
    ) -> dict[str, Any] | None:
        """Persist a merged tag alias mapping so subsequent rescans/inputs never recreate the deleted tag."""
        clean_name = alias_name.strip()
        clean_norm = alias_norm.strip()
        if not clean_name or not clean_norm or clean_norm == target_norm:
            return None

        # Flatten any existing aliases that pointed to this source tag (chain A -> B -> C becomes A -> C)
        conn.execute(
            """
            INSERT INTO tag_aliases (
                alias_name, alias_norm, target_tag_id, origin,
                affected_books, migrated_links, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(alias_norm) DO UPDATE SET
                alias_name = excluded.alias_name,
                target_tag_id = excluded.target_tag_id,
                origin = excluded.origin,
                affected_books = excluded.affected_books,
                migrated_links = excluded.migrated_links,
                created_at = excluded.created_at
            """,
            (
                clean_name,
                clean_norm,
                int(target_tag_id),
                origin,
                max(0, int(affected_books)),
                max(0, int(migrated_links)),
                now,
            ),
        )
        return {
            "alias_name": clean_name,
            "alias_norm": clean_norm,
            "target_tag_id": int(target_tag_id),
            "origin": origin,
            "affected_books": max(0, int(affected_books)),
            "migrated_links": max(0, int(migrated_links)),
            "created_at": now,
        }

    def list_tag_aliases(
        self,
        q: str = "",
        limit: int = 200,
        simplified: bool = False,
        opencc_mode: str = "tw2sp",
    ) -> dict[str, Any]:
        safe_limit = max(1, min(500, int(limit)))
        q_stripped = q.strip()
        q_norm = canonical_tag_key(q_stripped)

        params: list[Any] = []
        where_sql = ""
        if q_norm:
            where_sql = (
                "WHERE (a.alias_norm LIKE ? OR LOWER(a.alias_name) LIKE LOWER(?) "
                "OR t.name_norm LIKE ? OR LOWER(t.name) LIKE LOWER(?))"
            )
            params.extend([f"%{q_norm}%", f"%{q_stripped}%", f"%{q_norm}%", f"%{q_stripped}%"])

        with self.db.session() as conn:
            total_row = conn.execute(
                f"""
                SELECT COUNT(*) AS cnt
                FROM tag_aliases a
                JOIN tags t ON t.id = a.target_tag_id
                {where_sql}
                """,
                params,
            ).fetchone()
            total = int(total_row["cnt"] or 0)

            rows = conn.execute(
                f"""
                SELECT
                    a.id,
                    a.alias_name,
                    a.alias_norm,
                    a.target_tag_id,
                    a.origin,
                    a.affected_books,
                    a.migrated_links,
                    a.created_at,
                    t.name AS target_tag_name
                FROM tag_aliases a
                JOIN tags t ON t.id = a.target_tag_id
                {where_sql}
                ORDER BY a.created_at DESC, a.id DESC
                LIMIT ?
                """,
                [*params, safe_limit],
            ).fetchall()

        items: list[dict[str, Any]] = []
        for r in rows:
            aname = r["alias_name"]
            tname = r["target_tag_name"]
            items.append(
                {
                    "id": int(r["id"]),
                    "alias_name": aname,
                    "display_alias_name": to_simplified(aname, opencc_mode) if simplified else aname,
                    "alias_norm": r["alias_norm"],
                    "target_tag_id": int(r["target_tag_id"]),
                    "target_tag_name": tname,
                    "display_target_tag_name": to_simplified(tname, opencc_mode) if simplified else tname,
                    "origin": r["origin"],
                    "affected_books": int(r["affected_books"] or 0),
                    "migrated_links": int(r["migrated_links"] or 0),
                    "created_at": r["created_at"],
                }
            )
        return {"items": items, "total": total}

    def delete_tag_alias(self, alias_id: int) -> bool:
        with self.db.session() as conn:
            cur = conn.execute("DELETE FROM tag_aliases WHERE id = ?", (int(alias_id),))
            return cur.rowcount > 0

    def _get_or_create_tag_with_meta_in_conn(
        self,
        conn: sqlite3.Connection,
        name: str,
        color: str = "",
    ) -> tuple[dict[str, Any], str | None]:
        normalized_name, category = parse_tag_category(name)
        if not normalized_name:
            raise ValueError("Tag 名称不能为空。")
        if len(normalized_name) > 48:
            raise ValueError("Tag 名称长度不能超过 48 个字符。")

        name_norm = canonical_tag_key(normalized_name)
        if not name_norm:
            raise ValueError("Tag 名称不能为空。")

        existing = conn.execute(
            "SELECT * FROM tags WHERE name_norm = ? OR LOWER(name) = LOWER(?) LIMIT 1",
            (name_norm, normalized_name),
        ).fetchone()
        if existing:
            return dict(existing), None

        # Check persisted merge alias mapping so merged-away tag names redirect instead of being recreated
        alias_row = conn.execute(
            """
            SELECT a.alias_name, t.*
            FROM tag_aliases a
            JOIN tags t ON t.id = a.target_tag_id
            WHERE a.alias_norm = ?
            LIMIT 1
            """,
            (name_norm,),
        ).fetchone()
        if alias_row is not None:
            target_dict = {k: alias_row[k] for k in alias_row.keys() if k != "alias_name"}
            return target_dict, normalized_name

        now = utc_now_iso()
        cur = conn.execute(
            """
            INSERT INTO tags (name, name_norm, category, color, use_count, last_used_at, created_at)
            VALUES (?, ?, ?, ?, 0, ?, ?)
            """,
            (normalized_name, name_norm, category, color.strip(), now, now),
        )
        created = conn.execute("SELECT * FROM tags WHERE id = ?", (cur.lastrowid,)).fetchone()
        return dict(created), None

    def _get_or_create_tag_in_conn(self, conn: sqlite3.Connection, name: str, color: str = "") -> dict[str, Any]:
        tag_dict, _ = self._get_or_create_tag_with_meta_in_conn(conn, name=name, color=color)
        return tag_dict

    def create_or_get_tag(self, name: str, color: str = "") -> dict[str, Any]:
        with self.db.session() as conn:
            return self._get_or_create_tag_in_conn(conn, name=name, color=color)

    def create_or_get_tag_with_meta(self, name: str, color: str = "") -> tuple[dict[str, Any], str | None]:
        with self.db.session() as conn:
            return self._get_or_create_tag_with_meta_in_conn(conn, name=name, color=color)

    def update_tag(self, tag_id: int, name: str | None = None, color: str | None = None) -> dict[str, Any] | None:
        with self.db.session() as conn:
            existing = conn.execute("SELECT * FROM tags WHERE id = ?", (tag_id,)).fetchone()
            if not existing:
                return None

            new_color = color.strip() if color is not None else existing["color"]
            if name is None:
                conn.execute("UPDATE tags SET color = ? WHERE id = ?", (new_color, tag_id))
                row = conn.execute("SELECT * FROM tags WHERE id = ?", (tag_id,)).fetchone()
                return dict(row)

            parsed_name, parsed_cat = parse_tag_category(name)
            if not parsed_name:
                raise ValueError("Tag 名称不能为空。")
            new_norm = canonical_tag_key(parsed_name)

            conflict = conn.execute(
                "SELECT * FROM tags WHERE (name_norm = ? OR LOWER(name) = LOWER(?)) AND id != ? LIMIT 1",
                (new_norm, parsed_name, tag_id),
            ).fetchone()

            if conflict is None:
                alias_conflict = conn.execute(
                    """
                    SELECT t.*
                    FROM tag_aliases a
                    JOIN tags t ON t.id = a.target_tag_id
                    WHERE a.alias_norm = ? AND a.target_tag_id != ?
                    LIMIT 1
                    """,
                    (new_norm, tag_id),
                ).fetchone()
                if alias_conflict is not None:
                    conflict = alias_conflict

            if conflict is not None:
                target_id = int(conflict["id"])
                now = utc_now_iso()
                affected_books = [
                    int(r["book_id"])
                    for r in conn.execute("SELECT book_id FROM book_tags WHERE tag_id = ?", (tag_id,)).fetchall()
                ]
                ins_cur = conn.execute(
                    """
                    INSERT OR IGNORE INTO book_tags (book_id, tag_id, created_at)
                    SELECT book_id, ?, created_at FROM book_tags WHERE tag_id = ?
                    """,
                    (target_id, tag_id),
                )
                migrated_links = int(ins_cur.rowcount or 0)

                # Flatten any existing aliases targeting tag_id to target_id
                conn.execute(
                    "UPDATE tag_aliases SET target_tag_id = ? WHERE target_tag_id = ?",
                    (target_id, tag_id),
                )
                self._record_tag_alias_in_conn(
                    conn,
                    alias_name=existing["name"],
                    alias_norm=existing["name_norm"] or canonical_tag_key(existing["name"]),
                    target_tag_id=target_id,
                    target_norm=conflict["name_norm"] or canonical_tag_key(conflict["name"]),
                    origin="rename_merge",
                    affected_books=len(affected_books),
                    migrated_links=migrated_links,
                    now=now,
                )
                conn.execute(
                    "DELETE FROM tag_aliases WHERE alias_norm = ?",
                    (conflict["name_norm"] or canonical_tag_key(conflict["name"]),),
                )

                merged_use = int(conflict["use_count"] or 0) + int(existing["use_count"] or 0)
                merged_last = max(conflict["last_used_at"] or "", existing["last_used_at"] or "") or now
                conn.execute(
                    "UPDATE tags SET use_count = ?, last_used_at = ? WHERE id = ?",
                    (merged_use, merged_last, target_id),
                )
                conn.execute("DELETE FROM tags WHERE id = ?", (tag_id,))
                self._resync_book_tag_counts_in_conn(conn, affected_books)
                merged_row = conn.execute("SELECT * FROM tags WHERE id = ?", (target_id,)).fetchone()
                return dict(merged_row)

            # Pure rename: remove any alias whose key now equals the tag's own new canonical key
            conn.execute("DELETE FROM tag_aliases WHERE alias_norm = ?", (new_norm,))
            conn.execute(
                """
                UPDATE tags
                SET name = ?, name_norm = ?, category = ?, color = ?
                WHERE id = ?
                """,
                (parsed_name, new_norm, parsed_cat, new_color, tag_id),
            )
            updated = conn.execute("SELECT * FROM tags WHERE id = ?", (tag_id,)).fetchone()
            return dict(updated)

    @staticmethod
    def _resync_book_tag_counts_in_conn(conn: sqlite3.Connection, book_ids: list[int]) -> None:
        if not book_ids:
            return
        clean_ids = sorted({int(bid) for bid in book_ids if int(bid) > 0})
        if not clean_ids:
            return
        for start in range(0, len(clean_ids), 400):
            chunk = clean_ids[start : start + 400]
            ph = ",".join("?" for _ in chunk)
            conn.execute(
                f"""
                UPDATE books
                SET tag_count = (SELECT COUNT(*) FROM book_tags bt WHERE bt.book_id = books.id)
                WHERE id IN ({ph})
                """,
                chunk,
            )

    def merge_tags(self, source_tag_ids: list[int], target_tag_id: int) -> dict[str, Any]:
        """Atomically merge 1+ source tags into target_tag_id, migrating book links without duplicates."""
        target_id = int(target_tag_id)
        if target_id <= 0:
            raise ValueError("目标标签无效。")

        clean_sources = sorted({int(sid) for sid in source_tag_ids if int(sid) > 0 and int(sid) != target_id})
        if not clean_sources:
            raise ValueError("请选择至少一个需要合并的源标签，且不能与目标标签相同。")

        now = utc_now_iso()
        with self.db.session() as conn:
            target_row = conn.execute("SELECT * FROM tags WHERE id = ?", (target_id,)).fetchone()
            if target_row is None:
                raise ValueError("目标标签不存在。")

            src_ph = ",".join("?" for _ in clean_sources)
            source_rows = conn.execute(
                f"SELECT * FROM tags WHERE id IN ({src_ph})",
                clean_sources,
            ).fetchall()
            if not source_rows:
                raise ValueError("未找到有效的源标签。")

            found_source_ids = sorted(int(r["id"]) for r in source_rows)
            found_ph = ",".join("?" for _ in found_source_ids)

            source_book_counts: dict[int, int] = {
                int(r["tag_id"]): int(r["cnt"])
                for r in conn.execute(
                    f"SELECT tag_id, COUNT(*) AS cnt FROM book_tags WHERE tag_id IN ({found_ph}) GROUP BY tag_id",
                    found_source_ids,
                ).fetchall()
            }

            affected_books = [
                int(r["book_id"])
                for r in conn.execute(
                    f"SELECT DISTINCT book_id FROM book_tags WHERE tag_id IN ({found_ph})",
                    found_source_ids,
                ).fetchall()
            ]

            ins_cur = conn.execute(
                f"""
                INSERT OR IGNORE INTO book_tags (book_id, tag_id, created_at)
                SELECT book_id, ?, MIN(created_at)
                FROM book_tags
                WHERE tag_id IN ({found_ph})
                GROUP BY book_id
                """,
                [target_id, *found_source_ids],
            )
            migrated_links = int(ins_cur.rowcount or 0)

            # Flatten any previously recorded aliases that pointed to any merged source tag
            conn.execute(
                f"UPDATE tag_aliases SET target_tag_id = ? WHERE target_tag_id IN ({found_ph})",
                [target_id, *found_source_ids],
            )

            target_norm = target_row["name_norm"] or canonical_tag_key(target_row["name"])
            recorded_aliases: list[dict[str, Any]] = []
            for sr in source_rows:
                sid = int(sr["id"])
                rec = self._record_tag_alias_in_conn(
                    conn,
                    alias_name=sr["name"],
                    alias_norm=sr["name_norm"] or canonical_tag_key(sr["name"]),
                    target_tag_id=target_id,
                    target_norm=target_norm,
                    origin="merge",
                    affected_books=source_book_counts.get(sid, 0),
                    migrated_links=migrated_links if len(source_rows) == 1 else source_book_counts.get(sid, 0),
                    now=now,
                )
                if rec is not None:
                    recorded_aliases.append(rec)

            # Guarantee target itself cannot remain as an alias
            conn.execute("DELETE FROM tag_aliases WHERE alias_norm = ?", (target_norm,))

            conn.execute(f"DELETE FROM tags WHERE id IN ({found_ph})", found_source_ids)
            self._resync_book_tag_counts_in_conn(conn, affected_books)

            added_use = sum(int(r["use_count"] or 0) for r in source_rows)
            active_target_books = int(
                conn.execute(
                    """
                    SELECT COUNT(*) AS cnt
                    FROM book_tags bt
                    JOIN books b ON b.id = bt.book_id
                    WHERE bt.tag_id = ? AND b.is_missing = 0 AND b.is_excluded = 0 AND b.file_size > 0
                    """,
                    (target_id,),
                ).fetchone()["cnt"]
                or 0
            )
            next_use = max(int(target_row["use_count"] or 0) + added_use, active_target_books)
            conn.execute(
                "UPDATE tags SET use_count = ?, last_used_at = ? WHERE id = ?",
                (next_use, now, target_id),
            )

            updated_target = dict(conn.execute("SELECT * FROM tags WHERE id = ?", (target_id,)).fetchone())
            updated_target["book_count"] = active_target_books

        return {
            "target_tag": updated_target,
            "merged_source_ids": found_source_ids,
            "affected_books": len(affected_books),
            "migrated_links": migrated_links,
            "recorded_aliases": recorded_aliases,
        }

    def delete_tag(self, tag_id: int) -> bool:
        with self.db.session() as conn:
            affected_books = [
                int(r["book_id"])
                for r in conn.execute("SELECT book_id FROM book_tags WHERE tag_id = ?", (tag_id,)).fetchall()
            ]
            cur = conn.execute("DELETE FROM tags WHERE id = ?", (tag_id,))
            if cur.rowcount > 0:
                self._resync_book_tag_counts_in_conn(conn, affected_books)
                return True
            return False

    def _resolve_tag_names_to_ids(self, conn: sqlite3.Connection, names: list[str] | None) -> list[int]:
        if not names:
            return []
        resolved: list[int] = []
        for raw in names:
            canon = canonical_tag_key(raw)
            if not canon:
                continue
            row = conn.execute("SELECT id FROM tags WHERE name_norm = ? LIMIT 1", (canon,)).fetchone()
            if row:
                resolved.append(int(row["id"]))
                continue
            alias_row = conn.execute(
                "SELECT target_tag_id FROM tag_aliases WHERE alias_norm = ? LIMIT 1",
                (canon,),
            ).fetchone()
            if alias_row:
                resolved.append(int(alias_row["target_tag_id"]))
            else:
                resolved.append(-1)
        return resolved

    def _build_book_filter_sql(
        self,
        conn: sqlite3.Connection,
        *,
        q: str = "",
        organized: str = "all",
        reading_status: str = "all",
        ext: str = "all",
        favorite: bool = False,
        untagged: bool = False,
        unauthored: bool = False,
        min_rating: int = 0,
        include_authors: list[str] | None = None,
        exclude_authors: list[str] | None = None,
        include_tag_ids: list[int] | None = None,
        exclude_tag_ids: list[int] | None = None,
        include_tag_names: list[str] | None = None,
        exclude_tag_names: list[str] | None = None,
        include_missing: bool = False,
        include_excluded: bool = False,
        include_empty: bool = False,
    ) -> tuple[str, list[Any], bool]:
        conditions: list[str] = []
        params: list[Any] = []

        if not include_empty:
            conditions.append("b.file_size > 0")

        if not include_missing:
            conditions.append("b.is_missing = 0")

        if not include_excluded:
            conditions.append("b.is_excluded = 0")

        if organized == "true":
            conditions.append("b.organized = 1")
        elif organized == "false":
            conditions.append("b.organized = 0")

        if reading_status in VALID_READING_STATUSES:
            conditions.append("b.reading_status = ?")
            params.append(reading_status)

        norm_ext = ext.strip().lower()
        if norm_ext and norm_ext != "all":
            if not norm_ext.startswith("."):
                norm_ext = f".{norm_ext}"
            if norm_ext in SUPPORTED_EXTENSIONS:
                conditions.append("b.ext = ?")
                params.append(norm_ext)

        if favorite:
            conditions.append("b.is_favorite = 1")

        if untagged:
            conditions.append("b.tag_count = 0")

        if unauthored:
            conditions.append("b.author_norm = ''")

        if min_rating > 0:
            conditions.append("b.rating >= ?")
            params.append(min_rating)

        clean_inc_authors = sorted(
            {normalize_search_text(a) for a in (include_authors or []) if normalize_search_text(a)}
        )
        clean_exc_authors = sorted(
            {normalize_search_text(a) for a in (exclude_authors or []) if normalize_search_text(a)}
        )

        if unauthored and clean_inc_authors:
            return "", [], True

        if clean_inc_authors:
            eff_inc_authors = [a for a in clean_inc_authors if a not in set(clean_exc_authors)]
            if not eff_inc_authors:
                return "", [], True
            if len(eff_inc_authors) == 1:
                conditions.append("b.author_norm = ?")
                params.append(eff_inc_authors[0])
            else:
                auth_ph = ",".join("?" for _ in eff_inc_authors)
                conditions.append(f"b.author_norm IN ({auth_ph})")
                params.extend(eff_inc_authors)
        elif clean_exc_authors:
            if len(clean_exc_authors) == 1:
                conditions.append("b.author_norm != ?")
                params.append(clean_exc_authors[0])
            else:
                auth_ex_ph = ",".join("?" for _ in clean_exc_authors)
                conditions.append(f"b.author_norm NOT IN ({auth_ex_ph})")
                params.extend(clean_exc_authors)

        q_stripped = q.strip()
        if q_stripped:
            q_norm = normalize_search_text(q_stripped)
            like_norm = f"%{q_norm}%"
            like_raw = f"%{q_stripped}%"
            conditions.append(
                """
                (
                    b.title_norm LIKE ?
                    OR b.author_norm LIKE ?
                    OR b.filename_norm LIKE ?
                    OR b.folder_norm LIKE ?
                    OR LOWER(b.title) LIKE LOWER(?)
                    OR LOWER(b.author) LIKE LOWER(?)
                    OR b.id IN (
                        SELECT bt_q.book_id
                        FROM book_tags bt_q
                        JOIN tags t_q ON t_q.id = bt_q.tag_id
                        WHERE t_q.name_norm LIKE ? OR LOWER(t_q.name) LIKE LOWER(?)
                    )
                )
                """
            )
            params.extend([like_norm, like_norm, like_norm, like_norm, like_raw, like_raw, like_norm, like_raw])

        inc_ids = {int(tid) for tid in (include_tag_ids or []) if int(tid) > 0}
        for resolved_id in self._resolve_tag_names_to_ids(conn, include_tag_names):
            inc_ids.add(resolved_id)

        if -1 in inc_ids:
            return "", [], True

        clean_inc = sorted(inc_ids)
        if len(clean_inc) == 1:
            conditions.append("b.id IN (SELECT bt_in.book_id FROM book_tags bt_in WHERE bt_in.tag_id = ?)")
            params.append(clean_inc[0])
        elif len(clean_inc) > 1:
            placeholders = ",".join("?" for _ in clean_inc)
            conditions.append(
                f"""
                b.id IN (
                    SELECT bt_in.book_id
                    FROM book_tags bt_in
                    WHERE bt_in.tag_id IN ({placeholders})
                    GROUP BY bt_in.book_id
                    HAVING COUNT(DISTINCT bt_in.tag_id) = ?
                )
                """
            )
            params.extend(clean_inc)
            params.append(len(clean_inc))

        exc_ids = {int(tid) for tid in (exclude_tag_ids or []) if int(tid) > 0}
        for resolved_id in self._resolve_tag_names_to_ids(conn, exclude_tag_names):
            if resolved_id > 0:
                exc_ids.add(resolved_id)

        clean_exc = sorted(exc_ids)
        if clean_exc:
            if set(clean_inc) & set(clean_exc):
                return "", [], True
            placeholders = ",".join("?" for _ in clean_exc)
            conditions.append(
                f"""
                b.id NOT IN (
                    SELECT bt_ex.book_id
                    FROM book_tags bt_ex
                    WHERE bt_ex.tag_id IN ({placeholders})
                )
                """
            )
            params.extend(clean_exc)

        where_sql = f"WHERE {' AND '.join(conditions)}" if conditions else ""
        return where_sql, params, False

    def query_books(
        self,
        *,
        q: str = "",
        organized: str = "all",
        reading_status: str = "all",
        ext: str = "all",
        favorite: bool = False,
        untagged: bool = False,
        unauthored: bool = False,
        min_rating: int = 0,
        include_authors: list[str] | None = None,
        exclude_authors: list[str] | None = None,
        include_tag_ids: list[int] | None = None,
        exclude_tag_ids: list[int] | None = None,
        include_tag_names: list[str] | None = None,
        exclude_tag_names: list[str] | None = None,
        include_missing: bool = False,
        include_excluded: bool = False,
        sort: str = "recent_read",
        page: int = 1,
        page_size: int = 48,
        simplified: bool = False,
        opencc_mode: str = "tw2sp",
    ) -> dict[str, Any]:
        safe_page = max(1, page)
        safe_size = max(1, min(200, page_size))

        with self.db.session() as conn:
            where_sql, params, impossible = self._build_book_filter_sql(
                conn,
                q=q,
                organized=organized,
                reading_status=reading_status,
                ext=ext,
                favorite=favorite,
                untagged=untagged,
                unauthored=unauthored,
                min_rating=min_rating,
                include_authors=include_authors,
                exclude_authors=exclude_authors,
                include_tag_ids=include_tag_ids,
                exclude_tag_ids=exclude_tag_ids,
                include_tag_names=include_tag_names,
                exclude_tag_names=exclude_tag_names,
                include_missing=include_missing,
                include_excluded=include_excluded,
                include_empty=False,
            )

            if impossible:
                return {
                    "total": 0,
                    "page": safe_page,
                    "page_size": safe_size,
                    "items": [],
                    "facets": self._empty_facets(),
                    "tag_counts": {},
                    "author_counts": {},
                }

            facet_row = conn.execute(
                f"""
                SELECT
                    COUNT(*) AS total,
                    COALESCE(SUM(CASE WHEN b.organized = 1 THEN 1 ELSE 0 END), 0) AS organized,
                    COALESCE(SUM(CASE WHEN b.organized = 0 THEN 1 ELSE 0 END), 0) AS unorganized,
                    COALESCE(SUM(CASE WHEN b.reading_status = 'unread' THEN 1 ELSE 0 END), 0) AS unread,
                    COALESCE(SUM(CASE WHEN b.reading_status = 'reading' THEN 1 ELSE 0 END), 0) AS reading,
                    COALESCE(SUM(CASE WHEN b.reading_status = 'finished' THEN 1 ELSE 0 END), 0) AS finished,
                    COALESCE(SUM(CASE WHEN b.reading_status = 'dropped' THEN 1 ELSE 0 END), 0) AS dropped,
                    COALESCE(SUM(CASE WHEN b.ext = '.txt' THEN 1 ELSE 0 END), 0) AS txt_count,
                    COALESCE(SUM(CASE WHEN b.ext = '.docx' THEN 1 ELSE 0 END), 0) AS docx_count,
                    COALESCE(SUM(CASE WHEN b.ext = '.doc' THEN 1 ELSE 0 END), 0) AS doc_count,
                    COALESCE(SUM(CASE WHEN b.is_favorite = 1 THEN 1 ELSE 0 END), 0) AS favorites,
                    COALESCE(SUM(CASE WHEN b.tag_count = 0 THEN 1 ELSE 0 END), 0) AS untagged,
                    COALESCE(SUM(CASE WHEN b.author_norm = '' THEN 1 ELSE 0 END), 0) AS unauthored
                FROM books b
                {where_sql}
                """,
                params,
            ).fetchone()

            total = int(facet_row["total"] or 0)
            facets = {
                "total": total,
                "organized": int(facet_row["organized"] or 0),
                "unorganized": int(facet_row["unorganized"] or 0),
                "unread": int(facet_row["unread"] or 0),
                "reading": int(facet_row["reading"] or 0),
                "finished": int(facet_row["finished"] or 0),
                "dropped": int(facet_row["dropped"] or 0),
                "txt_count": int(facet_row["txt_count"] or 0),
                "docx_count": int(facet_row["docx_count"] or 0),
                "doc_count": int(facet_row["doc_count"] or 0),
                "favorites": int(facet_row["favorites"] or 0),
                "untagged": int(facet_row["untagged"] or 0),
                "unauthored": int(facet_row["unauthored"] or 0),
            }

            has_narrowing_filter = bool(
                q.strip()
                or organized != "all"
                or reading_status in VALID_READING_STATUSES
                or (ext.strip().lower() not in {"", "all"})
                or favorite
                or untagged
                or unauthored
                or min_rating > 0
                or include_authors
                or exclude_authors
                or include_tag_ids
                or exclude_tag_ids
                or include_tag_names
                or exclude_tag_names
                or include_missing
                or include_excluded
            )

            tag_counts: dict[int, int] = {}
            if total > 0:
                if not has_narrowing_filter:
                    tag_counts = self._compute_active_tag_counts_in_conn(conn)
                elif total <= 2500:
                    tag_count_rows = conn.execute(
                        f"""
                        SELECT bt.tag_id, COUNT(*) AS cnt
                        FROM (SELECT b.id FROM books b {where_sql}) mb
                        CROSS JOIN book_tags bt ON bt.book_id = mb.id
                        GROUP BY bt.tag_id
                        """,
                        params,
                    ).fetchall()
                    tag_counts = {int(r["tag_id"]): int(r["cnt"]) for r in tag_count_rows}
                else:
                    tag_count_rows = conn.execute(
                        f"""
                        SELECT bt.tag_id, COUNT(*) AS cnt
                        FROM books b
                        JOIN book_tags bt ON bt.book_id = b.id
                        {where_sql}
                        GROUP BY bt.tag_id
                        """,
                        params,
                    ).fetchall()
                    tag_counts = {int(r["tag_id"]): int(r["cnt"]) for r in tag_count_rows}

            # Disjunctive dynamic author counts (ignores include_authors so sibling OR choices remain visible)
            author_counts: dict[str, int] = {}
            if not unauthored:
                if include_authors:
                    auth_where_sql, auth_params, auth_imp = self._build_book_filter_sql(
                        conn,
                        q=q,
                        organized=organized,
                        reading_status=reading_status,
                        ext=ext,
                        favorite=favorite,
                        untagged=untagged,
                        unauthored=False,
                        min_rating=min_rating,
                        include_authors=None,
                        exclude_authors=exclude_authors,
                        include_tag_ids=include_tag_ids,
                        exclude_tag_ids=exclude_tag_ids,
                        include_tag_names=include_tag_names,
                        exclude_tag_names=exclude_tag_names,
                        include_missing=include_missing,
                        include_excluded=include_excluded,
                        include_empty=False,
                    )
                else:
                    auth_where_sql, auth_params, auth_imp = where_sql, params, False

                if not auth_imp and (total > 0 or include_authors):
                    auth_nonempty_clause = (
                        f"{auth_where_sql} AND b.author_norm != ''"
                        if auth_where_sql
                        else "WHERE b.author_norm != ''"
                    )
                    auth_rows = conn.execute(
                        f"""
                        SELECT b.author_norm AS norm_key, COUNT(*) AS cnt
                        FROM books b
                        {auth_nonempty_clause}
                        GROUP BY b.author_norm
                        """,
                        auth_params,
                    ).fetchall()
                    author_counts = {str(r["norm_key"]): int(r["cnt"]) for r in auth_rows}

            sort_map = {
                "recent_read": "CASE WHEN b.last_read_at IS NULL THEN 1 ELSE 0 END ASC, b.last_read_at DESC, b.updated_at DESC, b.id DESC",
                "updated_desc": "b.mtime_ns DESC, b.id DESC",
                "created_desc": "b.created_at DESC, b.id DESC",
                "title_asc": "b.title_norm ASC, b.id ASC",
                "rating_desc": "b.rating DESC, b.is_favorite DESC, b.title_norm ASC",
                "size_desc": "b.file_size DESC, b.id DESC",
            }
            order_sql = sort_map.get(sort, sort_map["recent_read"])
            offset = (safe_page - 1) * safe_size

            rows = (
                conn.execute(
                    f"""
                    SELECT
                        b.*,
                        rp.chapter_index AS progress_chapter_index,
                        rp.chapter_title AS progress_chapter_title,
                        rp.position_ratio AS progress_position_ratio,
                        rp.overall_percent AS progress_overall_percent,
                        rp.updated_at AS progress_updated_at,
                        (SELECT COUNT(*) FROM bookmarks bm WHERE bm.book_id = b.id) AS bookmark_count
                    FROM books b
                    LEFT JOIN reading_progress rp ON rp.book_id = b.id
                    {where_sql}
                    ORDER BY {order_sql}
                    LIMIT ? OFFSET ?
                    """,
                    [*params, safe_size, offset],
                ).fetchall()
                if total > 0
                else []
            )

            book_ids = [int(r["id"]) for r in rows]
            tags_by_book = self._fetch_tags_for_books(conn, book_ids, simplified=simplified, opencc_mode=opencc_mode)

        items = [
            self._serialize_book_row(r, tags_by_book.get(int(r["id"]), []), simplified=simplified, opencc_mode=opencc_mode)
            for r in rows
        ]

        return {
            "total": total,
            "page": safe_page,
            "page_size": safe_size,
            "items": items,
            "facets": facets,
            "tag_counts": tag_counts,
            "author_counts": author_counts,
        }

    def roam_books(
        self,
        *,
        q: str = "",
        organized: str = "all",
        reading_status: str = "all",
        ext: str = "all",
        favorite: bool = False,
        untagged: bool = False,
        unauthored: bool = False,
        min_rating: int = 0,
        include_authors: list[str] | None = None,
        exclude_authors: list[str] | None = None,
        include_tag_ids: list[int] | None = None,
        exclude_tag_ids: list[int] | None = None,
        include_tag_names: list[str] | None = None,
        exclude_tag_names: list[str] | None = None,
        exclude_book_ids: list[int] | None = None,
        limit: int = 6,
        simplified: bool = False,
        opencc_mode: str = "tw2sp",
    ) -> dict[str, Any]:
        """Sample random non-empty active books matching the current filter pool for swipe-to-roam discovery."""
        safe_limit = max(1, min(20, int(limit)))
        clean_exclude_books = sorted({int(bid) for bid in (exclude_book_ids or []) if int(bid) > 0})[:300]

        with self.db.session() as conn:
            where_sql, params, impossible = self._build_book_filter_sql(
                conn,
                q=q,
                organized=organized,
                reading_status=reading_status,
                ext=ext,
                favorite=favorite,
                untagged=untagged,
                unauthored=unauthored,
                min_rating=min_rating,
                include_authors=include_authors,
                exclude_authors=exclude_authors,
                include_tag_ids=include_tag_ids,
                exclude_tag_ids=exclude_tag_ids,
                include_tag_names=include_tag_names,
                exclude_tag_names=exclude_tag_names,
                include_missing=False,
                include_excluded=False,
                include_empty=False,
            )

            if impossible:
                return {"pool_total": 0, "items": []}

            pool_row = conn.execute(
                f"SELECT COUNT(*) AS cnt FROM books b {where_sql}",
                params,
            ).fetchone()
            pool_total = int(pool_row["cnt"] or 0)
            if pool_total == 0:
                return {"pool_total": 0, "items": []}

            select_prefix = """
                SELECT
                    b.*,
                    rp.chapter_index AS progress_chapter_index,
                    rp.chapter_title AS progress_chapter_title,
                    rp.position_ratio AS progress_position_ratio,
                    rp.overall_percent AS progress_overall_percent,
                    rp.updated_at AS progress_updated_at,
                    (SELECT COUNT(*) FROM bookmarks bm WHERE bm.book_id = b.id) AS bookmark_count
                FROM books b
                LEFT JOIN reading_progress rp ON rp.book_id = b.id
            """

            rows: list[sqlite3.Row] = []
            if clean_exclude_books:
                ex_ph = ",".join("?" for _ in clean_exclude_books)
                ex_where = (
                    f"{where_sql} AND b.id NOT IN ({ex_ph})"
                    if where_sql
                    else f"WHERE b.id NOT IN ({ex_ph})"
                )
                rows = conn.execute(
                    f"{select_prefix} {ex_where} ORDER BY RANDOM() LIMIT ?",
                    [*params, *clean_exclude_books, safe_limit],
                ).fetchall()

            if not rows:
                rows = conn.execute(
                    f"{select_prefix} {where_sql} ORDER BY RANDOM() LIMIT ?",
                    [*params, safe_limit],
                ).fetchall()

            book_ids = [int(r["id"]) for r in rows]
            tags_by_book = self._fetch_tags_for_books(conn, book_ids, simplified=simplified, opencc_mode=opencc_mode)

        items = [
            self._serialize_book_row(r, tags_by_book.get(int(r["id"]), []), simplified=simplified, opencc_mode=opencc_mode)
            for r in rows
        ]
        return {
            "pool_total": pool_total,
            "items": items,
        }

    def get_book(self, book_id: int, simplified: bool = False, opencc_mode: str = "tw2sp") -> dict[str, Any] | None:
        with self.db.session() as conn:
            row = conn.execute(
                """
                SELECT
                    b.*,
                    rp.chapter_index AS progress_chapter_index,
                    rp.chapter_title AS progress_chapter_title,
                    rp.position_ratio AS progress_position_ratio,
                    rp.paragraph_index AS progress_paragraph_index,
                    rp.overall_percent AS progress_overall_percent,
                    rp.updated_at AS progress_updated_at,
                    (SELECT COUNT(*) FROM bookmarks bm WHERE bm.book_id = b.id) AS bookmark_count
                FROM books b
                LEFT JOIN reading_progress rp ON rp.book_id = b.id
                WHERE b.id = ?
                """,
                (book_id,),
            ).fetchone()
            if not row:
                return None
            tags_map = self._fetch_tags_for_books(conn, [book_id], simplified=simplified, opencc_mode=opencc_mode)

        return self._serialize_book_row(row, tags_map.get(book_id, []), simplified=simplified, opencc_mode=opencc_mode)

    def _fetch_tags_for_books(
        self,
        conn: sqlite3.Connection,
        book_ids: list[int],
        *,
        simplified: bool = False,
        opencc_mode: str = "tw2sp",
    ) -> dict[int, list[dict[str, Any]]]:
        if not book_ids:
            return {}
        placeholders = ",".join("?" for _ in book_ids)
        rows = conn.execute(
            f"""
            SELECT bt.book_id, t.id, t.name, t.category, t.color
            FROM book_tags bt
            JOIN tags t ON t.id = bt.tag_id
            WHERE bt.book_id IN ({placeholders})
            ORDER BY
                CASE WHEN t.category = '' THEN 1 ELSE 0 END,
                t.category ASC,
                t.name_norm ASC
            """,
            book_ids,
        ).fetchall()

        result: dict[int, list[dict[str, Any]]] = {}
        for r in rows:
            bid = int(r["book_id"])
            name = r["name"]
            result.setdefault(bid, []).append(
                {
                    "id": int(r["id"]),
                    "name": name,
                    "display_name": to_simplified(name, opencc_mode) if simplified else name,
                    "category": r["category"],
                    "color": r["color"],
                }
            )
        return result

    def _serialize_book_row(
        self,
        row: sqlite3.Row,
        tags: list[dict[str, Any]],
        *,
        simplified: bool = False,
        opencc_mode: str = "tw2sp",
    ) -> dict[str, Any]:
        d = dict(row)
        title = d["title"]
        author = d["author"]
        prog_chapter_title = d.get("progress_chapter_title") or ""
        rel_path = d["rel_path"]
        parent_posix = Path(rel_path).parent.as_posix()
        folder_rel = "" if parent_posix == "." else f"{parent_posix}/"

        progress = None
        if d.get("progress_updated_at") is not None:
            progress = {
                "chapter_index": int(d.get("progress_chapter_index") or 0),
                "chapter_title": to_simplified(prog_chapter_title, opencc_mode) if simplified else prog_chapter_title,
                "position_ratio": float(d.get("progress_position_ratio") or 0.0),
                "paragraph_index": int(d.get("progress_paragraph_index") or 0),
                "overall_percent": round(float(d.get("progress_overall_percent") or 0.0), 1),
                "updated_at": d["progress_updated_at"],
            }

        return {
            "id": int(d["id"]),
            "rel_path": rel_path,
            "folder_rel": folder_rel,
            "filename": d["filename"],
            "ext": d["ext"],
            "title": title,
            "display_title": to_simplified(title, opencc_mode) if simplified else title,
            "author": author,
            "author_norm": d.get("author_norm") or normalize_search_text(author),
            "display_author": to_simplified(author, opencc_mode) if simplified else author,
            "file_size": int(d["file_size"]),
            "chapter_count": int(d["chapter_count"]),
            "organized": bool(d["organized"]),
            "reading_status": d["reading_status"],
            "rating": int(d["rating"]),
            "is_favorite": bool(d["is_favorite"]),
            "is_missing": bool(d["is_missing"]),
            "is_excluded": bool(d.get("is_excluded", 0)),
            "bookmark_count": int(d.get("bookmark_count") or 0),
            "created_at": d["created_at"],
            "updated_at": d["updated_at"],
            "last_read_at": d["last_read_at"],
            "tags": tags,
            "progress": progress,
        }

    def update_book(
        self,
        book_id: int,
        updates: dict[str, Any],
        *,
        simplified: bool = False,
        opencc_mode: str = "tw2sp",
    ) -> dict[str, Any] | None:
        now = utc_now_iso()
        with self.db.session() as conn:
            existing = conn.execute("SELECT * FROM books WHERE id = ?", (book_id,)).fetchone()
            if not existing:
                return None

            fields: list[str] = []
            params: list[Any] = []

            if "title" in updates and updates["title"] is not None:
                title = str(updates["title"]).strip()
                if not title:
                    raise ValueError("书名不能为空。")
                fields.extend(["title = ?", "title_custom = 1", "title_norm = ?"])
                params.extend([title, normalize_search_text(title)])

            if "author" in updates and updates["author"] is not None:
                author = str(updates["author"]).strip()
                fields.extend(["author = ?", "author_custom = 1", "author_norm = ?"])
                params.extend([author, normalize_search_text(author)])

            if "organized" in updates and updates["organized"] is not None:
                fields.append("organized = ?")
                params.append(1 if bool(updates["organized"]) else 0)

            if "reading_status" in updates and updates["reading_status"] is not None:
                status = str(updates["reading_status"]).strip()
                if status not in VALID_READING_STATUSES:
                    raise ValueError(f"无效的阅读状态：{status}")
                fields.append("reading_status = ?")
                params.append(status)

            if "rating" in updates and updates["rating"] is not None:
                rating = max(0, min(5, int(updates["rating"])))
                fields.append("rating = ?")
                params.append(rating)

            if "is_favorite" in updates and updates["is_favorite"] is not None:
                fields.append("is_favorite = ?")
                params.append(1 if bool(updates["is_favorite"]) else 0)

            if fields:
                fields.append("updated_at = ?")
                params.append(now)
                params.append(book_id)
                conn.execute(f"UPDATE books SET {', '.join(fields)} WHERE id = ?", params)

            if "tag_ids" in updates and updates["tag_ids"] is not None:
                old_tag_ids = {
                    int(r["tag_id"])
                    for r in conn.execute("SELECT tag_id FROM book_tags WHERE book_id = ?", (book_id,)).fetchall()
                }
                tag_ids = sorted({int(tid) for tid in updates["tag_ids"] if int(tid) > 0})
                new_tag_set = set(tag_ids)
                conn.execute("DELETE FROM book_tags WHERE book_id = ?", (book_id,))
                for tid in tag_ids:
                    conn.execute(
                        "INSERT OR IGNORE INTO book_tags (book_id, tag_id, created_at) VALUES (?, ?, ?)",
                        (book_id, tid, now),
                    )
                    conn.execute(
                        "UPDATE tags SET use_count = use_count + 1, last_used_at = ? WHERE id = ?",
                        (now, tid),
                    )

                if self.is_duplicate_tag_sync_enabled_in_conn(conn):
                    sib_ids = sorted(self._find_active_sibling_ids_in_conn(conn, {book_id}))
                    if sib_ids:
                        added_tids = sorted(new_tag_set - old_tag_ids)
                        removed_tids = sorted(old_tag_ids - new_tag_set)
                        for tid in added_tids:
                            for sib_id in sib_ids:
                                conn.execute(
                                    "INSERT OR IGNORE INTO book_tags (book_id, tag_id, created_at) VALUES (?, ?, ?)",
                                    (sib_id, tid, now),
                                )
                        if removed_tids:
                            sib_ph = ",".join("?" for _ in sib_ids)
                            rem_ph = ",".join("?" for _ in removed_tids)
                            conn.execute(
                                f"DELETE FROM book_tags WHERE book_id IN ({sib_ph}) AND tag_id IN ({rem_ph})",
                                [*sib_ids, *removed_tids],
                            )

            if (
                "author" in updates
                and updates["author"]
                and str(updates["author"]).strip()
                and self.is_duplicate_tag_sync_enabled_in_conn(conn)
            ):
                clean_author = str(updates["author"]).strip()
                sib_ids = sorted(self._find_active_sibling_ids_in_conn(conn, {book_id}))
                if sib_ids:
                    sib_ph = ",".join("?" for _ in sib_ids)
                    conn.execute(
                        f"""
                        UPDATE books
                        SET author = ?, author_norm = ?, updated_at = ?
                        WHERE id IN ({sib_ph}) AND TRIM(author) = ''
                        """,
                        [clean_author, normalize_search_text(clean_author), now, *sib_ids],
                    )

        return self.get_book(book_id, simplified=simplified, opencc_mode=opencc_mode)

    def update_chapter_count(self, book_id: int, chapter_count: int) -> None:
        with self.db.session() as conn:
            conn.execute(
                "UPDATE books SET chapter_count = ? WHERE id = ? AND chapter_count != ?",
                (chapter_count, book_id, chapter_count),
            )

    def attach_tag_to_book_with_meta(
        self,
        book_id: int,
        *,
        tag_id: int | None = None,
        tag_name: str | None = None,
        color: str = "",
    ) -> tuple[dict[str, Any] | None, str | None]:
        if tag_id is None and not (tag_name and tag_name.strip()):
            raise ValueError("必须提供 tag_id 或 tag_name。")

        redirected_from: str | None = None
        now = utc_now_iso()
        with self.db.session() as conn:
            book_exists = conn.execute("SELECT 1 FROM books WHERE id = ?", (book_id,)).fetchone()
            if not book_exists:
                return None, None

            if tag_id is None:
                tag, redirected_from = self._get_or_create_tag_with_meta_in_conn(conn, name=tag_name or "", color=color)
                resolved_tag_id = int(tag["id"])
            else:
                resolved_tag_id = int(tag_id)
                tag_exists = conn.execute("SELECT 1 FROM tags WHERE id = ?", (resolved_tag_id,)).fetchone()
                if not tag_exists:
                    raise ValueError("指定的 Tag 不存在。")

            cur = conn.execute(
                "INSERT OR IGNORE INTO book_tags (book_id, tag_id, created_at) VALUES (?, ?, ?)",
                (book_id, resolved_tag_id, now),
            )
            added_count = int(cur.rowcount or 0)

            if self.is_duplicate_tag_sync_enabled_in_conn(conn):
                for sib_id in sorted(self._find_active_sibling_ids_in_conn(conn, {book_id})):
                    sib_cur = conn.execute(
                        "INSERT OR IGNORE INTO book_tags (book_id, tag_id, created_at) VALUES (?, ?, ?)",
                        (sib_id, resolved_tag_id, now),
                    )
                    if sib_cur.rowcount > 0:
                        added_count += 1
                        conn.execute("UPDATE books SET updated_at = ? WHERE id = ?", (now, sib_id))

            if added_count > 0:
                conn.execute(
                    "UPDATE tags SET use_count = use_count + ?, last_used_at = ? WHERE id = ?",
                    (added_count, now, resolved_tag_id),
                )
            else:
                conn.execute("UPDATE tags SET last_used_at = ? WHERE id = ?", (now, resolved_tag_id))
            conn.execute("UPDATE books SET updated_at = ? WHERE id = ?", (now, book_id))

        return self.get_book(book_id), redirected_from

    def attach_tag_to_book(
        self,
        book_id: int,
        *,
        tag_id: int | None = None,
        tag_name: str | None = None,
        color: str = "",
    ) -> dict[str, Any] | None:
        book, _ = self.attach_tag_to_book_with_meta(
            book_id,
            tag_id=tag_id,
            tag_name=tag_name,
            color=color,
        )
        return book

    def detach_tag_from_book(self, book_id: int, tag_id: int) -> dict[str, Any] | None:
        now = utc_now_iso()
        with self.db.session() as conn:
            book_exists = conn.execute("SELECT 1 FROM books WHERE id = ?", (book_id,)).fetchone()
            if not book_exists:
                return None
            target_ids = [book_id]
            if self.is_duplicate_tag_sync_enabled_in_conn(conn):
                target_ids.extend(sorted(self._find_active_sibling_ids_in_conn(conn, {book_id})))
            id_ph = ",".join("?" for _ in target_ids)
            conn.execute(
                f"DELETE FROM book_tags WHERE book_id IN ({id_ph}) AND tag_id = ?",
                [*target_ids, tag_id],
            )
            conn.execute(
                f"UPDATE books SET updated_at = ? WHERE id IN ({id_ph})",
                [now, *target_ids],
            )
        return self.get_book(book_id)

    def batch_update_books(self, book_ids: list[int], payload: dict[str, Any]) -> int:
        clean_ids = sorted({int(bid) for bid in book_ids if int(bid) > 0})
        if not clean_ids:
            return 0

        now = utc_now_iso()
        placeholders = ",".join("?" for _ in clean_ids)

        with self.db.session() as conn:
            fields: list[str] = []
            params: list[Any] = []

            if payload.get("organized") is not None:
                fields.append("organized = ?")
                params.append(1 if bool(payload["organized"]) else 0)

            if payload.get("reading_status") is not None:
                status = str(payload["reading_status"]).strip()
                if status not in VALID_READING_STATUSES:
                    raise ValueError(f"无效的阅读状态：{status}")
                fields.append("reading_status = ?")
                params.append(status)

            if payload.get("is_favorite") is not None:
                fields.append("is_favorite = ?")
                params.append(1 if bool(payload["is_favorite"]) else 0)

            if payload.get("rating") is not None:
                rating = max(0, min(5, int(payload["rating"])))
                fields.append("rating = ?")
                params.append(rating)

            if fields:
                fields.append("updated_at = ?")
                params.append(now)
                conn.execute(
                    f"UPDATE books SET {', '.join(fields)} WHERE id IN ({placeholders})",
                    [*params, *clean_ids],
                )

            add_tag_set = {int(tid) for tid in (payload.get("add_tag_ids") or []) if int(tid) > 0}
            for raw_name in payload.get("add_tag_names") or []:
                if raw_name and str(raw_name).strip():
                    tag_dict = self._get_or_create_tag_in_conn(conn, str(raw_name))
                    add_tag_set.add(int(tag_dict["id"]))

            tag_target_ids = list(clean_ids)
            if (add_tag_set or payload.get("remove_tag_ids") or payload.get("remove_tag_names")) and self.is_duplicate_tag_sync_enabled_in_conn(conn):
                sib_ids = self._find_active_sibling_ids_in_conn(conn, set(clean_ids))
                if sib_ids:
                    tag_target_ids = sorted(set(clean_ids) | sib_ids)

            for tid in sorted(add_tag_set):
                for bid in tag_target_ids:
                    conn.execute(
                        "INSERT OR IGNORE INTO book_tags (book_id, tag_id, created_at) VALUES (?, ?, ?)",
                        (bid, tid, now),
                    )
                conn.execute(
                    "UPDATE tags SET use_count = use_count + ?, last_used_at = ? WHERE id = ?",
                    (len(tag_target_ids), now, tid),
                )

            remove_tag_set = {int(tid) for tid in (payload.get("remove_tag_ids") or []) if int(tid) > 0}
            for raw_name in payload.get("remove_tag_names") or []:
                canon = canonical_tag_key(str(raw_name))
                if canon:
                    r = conn.execute("SELECT id FROM tags WHERE name_norm = ? LIMIT 1", (canon,)).fetchone()
                    if r:
                        remove_tag_set.add(int(r["id"]))

            if remove_tag_set:
                rem_list = sorted(remove_tag_set)
                target_ph = ",".join("?" for _ in tag_target_ids)
                tag_ph = ",".join("?" for _ in rem_list)
                conn.execute(
                    f"DELETE FROM book_tags WHERE book_id IN ({target_ph}) AND tag_id IN ({tag_ph})",
                    [*tag_target_ids, *rem_list],
                )

        return len(clean_ids)

    def save_reading_progress(
        self,
        book_id: int,
        *,
        chapter_index: int,
        chapter_title: str,
        position_ratio: float,
        paragraph_index: int,
        overall_percent: float,
    ) -> dict[str, Any] | None:
        now = utc_now_iso()
        safe_ratio = max(0.0, min(1.0, float(position_ratio)))
        safe_percent = max(0.0, min(100.0, float(overall_percent)))
        safe_para = max(0, int(paragraph_index))
        safe_chap = max(0, int(chapter_index))

        with self.db.session() as conn:
            book = conn.execute("SELECT id, reading_status FROM books WHERE id = ?", (book_id,)).fetchone()
            if not book:
                return None

            conn.execute(
                """
                INSERT INTO reading_progress (
                    book_id, chapter_index, chapter_title, position_ratio,
                    paragraph_index, overall_percent, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(book_id) DO UPDATE SET
                    chapter_index = excluded.chapter_index,
                    chapter_title = excluded.chapter_title,
                    position_ratio = excluded.position_ratio,
                    paragraph_index = excluded.paragraph_index,
                    overall_percent = excluded.overall_percent,
                    updated_at = excluded.updated_at
                """,
                (book_id, safe_chap, chapter_title.strip()[:120], safe_ratio, safe_para, safe_percent, now),
            )

            if book["reading_status"] == "unread":
                conn.execute(
                    "UPDATE books SET reading_status = 'reading', last_read_at = ?, updated_at = ? WHERE id = ?",
                    (now, now, book_id),
                )
            else:
                conn.execute(
                    "UPDATE books SET last_read_at = ? WHERE id = ?",
                    (now, book_id),
                )

        return {
            "book_id": book_id,
            "chapter_index": safe_chap,
            "chapter_title": chapter_title,
            "position_ratio": safe_ratio,
            "paragraph_index": safe_para,
            "overall_percent": round(safe_percent, 1),
            "updated_at": now,
        }

    def list_bookmarks(
        self,
        book_id: int,
        *,
        simplified: bool = False,
        opencc_mode: str = "tw2sp",
    ) -> list[dict[str, Any]]:
        with self.db.session() as conn:
            rows = conn.execute(
                """
                SELECT id, book_id, chapter_index, chapter_title, paragraph_index,
                       position_ratio, excerpt, note, created_at
                FROM bookmarks
                WHERE book_id = ?
                ORDER BY chapter_index ASC, position_ratio ASC, id DESC
                """,
                (book_id,),
            ).fetchall()

        items: list[dict[str, Any]] = []
        for r in rows:
            item = dict(r)
            if simplified:
                item["display_chapter_title"] = to_simplified(item["chapter_title"], opencc_mode)
                item["display_excerpt"] = to_simplified(item["excerpt"], opencc_mode)
            else:
                item["display_chapter_title"] = item["chapter_title"]
                item["display_excerpt"] = item["excerpt"]
            items.append(item)
        return items

    def create_bookmark(
        self,
        book_id: int,
        *,
        chapter_index: int,
        chapter_title: str,
        paragraph_index: int = 0,
        position_ratio: float = 0.0,
        excerpt: str = "",
        note: str = "",
    ) -> dict[str, Any] | None:
        now = utc_now_iso()
        with self.db.session() as conn:
            book_exists = conn.execute("SELECT 1 FROM books WHERE id = ?", (book_id,)).fetchone()
            if not book_exists:
                return None

            cur = conn.execute(
                """
                INSERT INTO bookmarks (
                    book_id, chapter_index, chapter_title, paragraph_index,
                    position_ratio, excerpt, note, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    book_id,
                    max(0, int(chapter_index)),
                    chapter_title.strip()[:120],
                    max(0, int(paragraph_index)),
                    max(0.0, min(1.0, float(position_ratio))),
                    excerpt.strip()[:160],
                    note.strip()[:200],
                    now,
                ),
            )
            row = conn.execute("SELECT * FROM bookmarks WHERE id = ?", (cur.lastrowid,)).fetchone()
            return dict(row)

    def update_bookmark_note(self, book_id: int, bookmark_id: int, note: str) -> dict[str, Any] | None:
        with self.db.session() as conn:
            cur = conn.execute(
                "UPDATE bookmarks SET note = ? WHERE id = ? AND book_id = ?",
                (note.strip()[:200], bookmark_id, book_id),
            )
            if cur.rowcount == 0:
                return None
            row = conn.execute("SELECT * FROM bookmarks WHERE id = ?", (bookmark_id,)).fetchone()
            return dict(row)

    def delete_bookmark(self, book_id: int, bookmark_id: int) -> bool:
        with self.db.session() as conn:
            cur = conn.execute("DELETE FROM bookmarks WHERE id = ? AND book_id = ?", (bookmark_id, book_id))
            return cur.rowcount > 0
