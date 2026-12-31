"""Non-blocking background & incremental library scanner with 0B filter, #tag extraction, and dir pruning."""

from __future__ import annotations

import hashlib
import os
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

from app.converter import normalize_search_text
from app.db import Database, canonical_tag_key, parse_tag_category, utc_now_iso
from app.exclusions import ExclusionMatcher
from app.parser import (
    SUPPORTED_EXTENSIONS,
    BookParserService,
    extract_leading_txt_hashtags,
    has_effective_content,
)
from app.pixiv_metadata import (
    extract_pixiv_path_author,
    has_pixiv_marker,
    parse_book_metadata,
    parse_filename_metadata,
)
from app.repository import BookRepository


def compute_file_sha256(file_path: Path) -> str:
    """Compute SHA-256 content fingerprint in 64KB chunks with minimal memory overhead."""
    hasher = hashlib.sha256()
    with file_path.open("rb") as f:
        while True:
            chunk = f.read(65536)
            if not chunk:
                break
            hasher.update(chunk)
    return hasher.hexdigest()


class LibraryScanner:
    """Thread-safe incremental & force library scanner with directory pruning, 0B skip, and TXT #tag extraction."""

    def __init__(
        self,
        db: Database,
        novels_dir: Path,
        parser: BookParserService | None = None,
    ) -> None:
        self.db = db
        self.novels_dir = novels_dir
        self.parser = parser

        self._run_lock = threading.Lock()
        self._state_lock = threading.Lock()
        self._status: dict[str, Any] = {
            "running": False,
            "mode": "incremental",
            "phase": "idle",
            "total_files": 0,
            "processed_files": 0,
            "percent": 0.0,
            "current_file": "",
            "started_at": None,
            "finished_at": None,
            "error": None,
            "last_result": None,
        }

    def get_status(self) -> dict[str, Any]:
        with self._state_lock:
            return dict(self._status)

    def _update_state(self, **kwargs: Any) -> None:
        with self._state_lock:
            self._status.update(kwargs)

    def start_async_scan(self, force: bool = False) -> dict[str, Any]:
        with self._state_lock:
            if self._status["running"]:
                return dict(self._status)
            self._status.update(
                {
                    "running": True,
                    "mode": "force" if force else "incremental",
                    "phase": "discovering",
                    "total_files": 0,
                    "processed_files": 0,
                    "percent": 0.0,
                    "current_file": "",
                    "started_at": utc_now_iso(),
                    "finished_at": None,
                    "error": None,
                }
            )
            snapshot = dict(self._status)

        worker = threading.Thread(
            target=self._run_scan_worker,
            args=(force,),
            name="novel-reader-scanner",
            daemon=True,
        )
        worker.start()
        return snapshot

    def _run_scan_worker(self, force: bool) -> None:
        try:
            self.scan(force=force, _from_worker=True)
        except Exception as exc:  # pragma: no cover
            self._update_state(
                running=False,
                phase="failed",
                finished_at=utc_now_iso(),
                error=str(exc),
            )

    def _load_active_matcher(self) -> ExclusionMatcher:
        with self.db.session() as conn:
            rows = conn.execute(
                "SELECT id, pattern, rule_type, enabled FROM exclude_rules WHERE enabled = 1 ORDER BY id ASC"
            ).fetchall()
        return ExclusionMatcher([dict(r) for r in rows])

    @staticmethod
    def _bind_extracted_tags_in_conn(
        conn: sqlite3.Connection,
        book_id: int,
        raw_tags: list[str],
        tag_cache_by_norm: dict[str, int],
        alias_map_by_norm: dict[str, int],
        now: str,
    ) -> tuple[int, int]:
        """Attach extracted #tags using case/Simp-Trad normalization and persisted merge alias redirects."""
        bound = 0
        redirected = 0
        for raw in raw_tags:
            parsed_name, category = parse_tag_category(raw)
            if not parsed_name:
                continue
            canon = canonical_tag_key(parsed_name)
            if not canon:
                continue

            # Intercept previously merged alias names first so deleted source tags never resurrect on rescan
            tag_id = alias_map_by_norm.get(canon)
            if tag_id is not None:
                redirected += 1
            else:
                tag_id = tag_cache_by_norm.get(canon)
                if tag_id is None:
                    existing = conn.execute(
                        "SELECT id FROM tags WHERE name_norm = ? OR LOWER(name) = LOWER(?) LIMIT 1",
                        (canon, parsed_name),
                    ).fetchone()
                    if existing is not None:
                        tag_id = int(existing["id"])
                    else:
                        cur = conn.execute(
                            """
                            INSERT INTO tags (name, name_norm, category, color, use_count, last_used_at, created_at)
                            VALUES (?, ?, ?, '', 0, ?, ?)
                            """,
                            (parsed_name, canon, category, now, now),
                        )
                        tag_id = int(cur.lastrowid)
                    tag_cache_by_norm[canon] = tag_id

            ins = conn.execute(
                "INSERT OR IGNORE INTO book_tags (book_id, tag_id, created_at) VALUES (?, ?, ?)",
                (book_id, tag_id, now),
            )
            if ins.rowcount > 0:
                conn.execute(
                    "UPDATE tags SET use_count = use_count + 1, last_used_at = ? WHERE id = ?",
                    (now, tag_id),
                )
                bound += 1
        return bound, redirected

    def scan(self, force: bool = False, *, _from_worker: bool = False) -> dict[str, Any]:
        with self._run_lock:
            t0 = time.perf_counter()
            started_at = utc_now_iso()
            if not _from_worker:
                self._update_state(
                    running=True,
                    mode="force" if force else "incremental",
                    phase="discovering",
                    total_files=0,
                    processed_files=0,
                    percent=0.0,
                    current_file="",
                    started_at=started_at,
                    finished_at=None,
                    error=None,
                )

            try:
                result = self._execute_scan(force=force, started_at=started_at, t0=t0)
                self._update_state(
                    running=False,
                    phase="completed",
                    percent=100.0,
                    current_file="",
                    finished_at=result["scanned_at"],
                    last_result=result,
                    error=None,
                )
                return result
            except Exception as exc:
                self._update_state(
                    running=False,
                    phase="failed",
                    current_file="",
                    finished_at=utc_now_iso(),
                    error=str(exc),
                )
                raise

    def _execute_scan(self, *, force: bool, started_at: str, t0: float) -> dict[str, Any]:
        self.novels_dir.mkdir(parents=True, exist_ok=True)
        root = self.novels_dir.resolve()
        root_is_pixiv = any(has_pixiv_marker(part) for part in root.parts)
        matcher = self._load_active_matcher()
        filter_forum = self.parser.filter_forum_lines if self.parser is not None else True

        disk_files: dict[str, tuple[Path, int, int, str]] = {}
        empty_paths_on_disk: set[str] = set()
        pruned_dirs = 0
        skipped_excluded_files = 0
        skipped_empty_files = 0

        for dirpath, dirnames, filenames in os.walk(root):
            rel_dir_path = Path(dirpath).relative_to(root).as_posix()
            rel_dir = "" if rel_dir_path == "." else rel_dir_path

            kept_dirs: list[str] = []
            for d in dirnames:
                if d.startswith("."):
                    continue
                child_rel_dir = f"{rel_dir}/{d}" if rel_dir else d
                if matcher.is_dir_excluded(child_rel_dir):
                    pruned_dirs += 1
                    continue
                kept_dirs.append(d)
            dirnames[:] = kept_dirs

            for fname in filenames:
                if fname.startswith(".") or fname.startswith("~$"):
                    continue
                rel_path = f"{rel_dir}/{fname}" if rel_dir else fname
                if matcher.is_file_excluded(rel_path):
                    skipped_excluded_files += 1
                    continue
                ext = Path(fname).suffix.lower()
                if ext not in SUPPORTED_EXTENSIONS:
                    continue
                full_path = Path(dirpath) / fname
                try:
                    st = full_path.stat()
                except OSError:
                    continue

                if not has_effective_content(full_path, st.st_size, ext, filter_forum_lines=filter_forum):
                    skipped_empty_files += 1
                    empty_paths_on_disk.add(rel_path)
                    continue

                disk_files[rel_path] = (full_path, st.st_size, st.st_mtime_ns, ext)

        total_on_disk = len(disk_files)
        self._update_state(
            phase="scanning",
            total_files=total_on_disk,
            processed_files=0,
            percent=100.0 if total_on_disk == 0 else 0.0,
        )

        added = 0
        updated = 0
        relinked = 0
        unchanged = 0
        marked_missing = 0
        excluded_hidden = 0
        auto_tagged_books = 0
        auto_author_books = 0
        alias_redirected_count = 0
        synced_duplicate_books = 0
        synced_duplicate_tag_links = 0
        cache_invalidated_ids: list[int] = []

        if force and self.parser is not None:
            self.parser.clear_all_extracted_caches()

        with self.db.session() as conn:
            existing_rows = conn.execute(
                """
                SELECT id, content_hash, rel_path, filename, title, title_custom,
                       author, author_custom, file_size, mtime_ns, auto_tag_scanned,
                       is_missing, is_excluded
                FROM books
                """
            ).fetchall()

            existing_by_path: dict[str, dict[str, Any]] = {
                row["rel_path"]: dict(row) for row in existing_rows
            }

            tag_cache_by_norm: dict[str, int] = {
                r["name_norm"]: int(r["id"])
                for r in conn.execute("SELECT id, name_norm FROM tags").fetchall()
            }
            alias_map_by_norm: dict[str, int] = {
                r["alias_norm"]: int(r["target_tag_id"])
                for r in conn.execute("SELECT alias_norm, target_tag_id FROM tag_aliases").fetchall()
            }

            now = utc_now_iso()
            excluded_existing_ids: set[int] = set()
            empty_existing_ids: set[int] = set()

            for row_dict in existing_by_path.values():
                rid = int(row_dict["id"])
                rpath = row_dict["rel_path"]
                if matcher.is_file_excluded(rpath):
                    excluded_existing_ids.add(rid)
                    if int(row_dict["is_excluded"] or 0) == 0:
                        conn.execute(
                            "UPDATE books SET is_excluded = 1, updated_at = ? WHERE id = ?",
                            (now, rid),
                        )
                        excluded_hidden += 1
                elif rpath in empty_paths_on_disk:
                    empty_existing_ids.add(rid)
                    if int(row_dict["file_size"] or 0) > 0:
                        conn.execute(
                            "UPDATE books SET file_size = 0, updated_at = ? WHERE id = ?",
                            (now, rid),
                        )

            orphan_candidates_by_hash: dict[str, list[dict[str, Any]]] = {}
            for row_dict in existing_by_path.values():
                rid = int(row_dict["id"])
                if (
                    rid not in excluded_existing_ids
                    and rid not in empty_existing_ids
                    and row_dict["rel_path"] not in disk_files
                ):
                    orphan_candidates_by_hash.setdefault(row_dict["content_hash"], []).append(row_dict)

            claimed_orphan_ids: set[int] = set()

            for idx, (rel_path, (full_path, size, mtime_ns, ext)) in enumerate(sorted(disk_files.items()), start=1):
                filename = full_path.name
                folder_part = str(Path(rel_path).parent.as_posix())
                if folder_part == ".":
                    folder_part = ""

                if idx == 1 or idx == total_on_disk or idx % 10 == 0:
                    pct = round((idx / max(1, total_on_disk)) * 100.0, 1)
                    self._update_state(
                        processed_files=idx,
                        percent=pct,
                        current_file=filename,
                    )

                if rel_path in existing_by_path:
                    row = existing_by_path[rel_path]
                    rid = int(row["id"])
                    was_excluded_or_missing = int(row["is_missing"] or 0) != 0 or int(row["is_excluded"] or 0) != 0
                    is_same_stat = row["file_size"] == size and row["mtime_ns"] == mtime_ns
                    needs_auto_tag_backfill = ext == ".txt" and int(row.get("auto_tag_scanned") or 0) == 0

                    if is_same_stat and not was_excluded_or_missing and not force:
                        if int(row.get("author_custom") or 0) == 0:
                            pixiv_author = extract_pixiv_path_author(rel_path, root_is_pixiv=root_is_pixiv)
                            if pixiv_author:
                                p_title, p_author = parse_book_metadata(
                                    full_path.stem, rel_path=rel_path, root_is_pixiv=root_is_pixiv
                                )
                                curr_author = str(row.get("author") or "").strip()
                                next_title = row["title"] if row["title_custom"] else p_title
                                if p_author and (curr_author != p_author or next_title != row["title"]):
                                    conn.execute(
                                        """
                                        UPDATE books
                                        SET title = ?, title_norm = ?, author = ?, author_norm = ?, updated_at = ?
                                        WHERE id = ?
                                        """,
                                        (
                                            next_title,
                                            normalize_search_text(next_title),
                                            p_author,
                                            normalize_search_text(p_author),
                                            now,
                                            rid,
                                        ),
                                    )
                                    if curr_author != p_author:
                                        auto_author_books += 1
                        if needs_auto_tag_backfill:
                            found_tags = extract_leading_txt_hashtags(full_path)
                            if found_tags:
                                bound, redir = self._bind_extracted_tags_in_conn(
                                    conn, rid, found_tags, tag_cache_by_norm, alias_map_by_norm, now
                                )
                                alias_redirected_count += redir
                                if bound > 0:
                                    auto_tagged_books += 1
                            conn.execute("UPDATE books SET auto_tag_scanned = 1 WHERE id = ?", (rid,))
                        unchanged += 1
                        continue

                    if is_same_stat and was_excluded_or_missing and not force:
                        pixiv_author = extract_pixiv_path_author(rel_path, root_is_pixiv=root_is_pixiv)
                        p_title, p_author = parse_book_metadata(
                            full_path.stem, rel_path=rel_path, root_is_pixiv=root_is_pixiv
                        )
                        next_title = row["title"] if row["title_custom"] else p_title
                        curr_author = str(row.get("author") or "").strip()
                        next_author = (
                            row["author"]
                            if (row["author_custom"] or (curr_author and not p_author))
                            else p_author
                        )
                        if pixiv_author and next_author and curr_author != next_author:
                            auto_author_books += 1
                        if needs_auto_tag_backfill:
                            found_tags = extract_leading_txt_hashtags(full_path)
                            if found_tags:
                                bound, redir = self._bind_extracted_tags_in_conn(
                                    conn, rid, found_tags, tag_cache_by_norm, alias_map_by_norm, now
                                )
                                alias_redirected_count += redir
                                if bound > 0:
                                    auto_tagged_books += 1
                        conn.execute(
                            """
                            UPDATE books
                            SET title = ?, title_norm = ?, author = ?, author_norm = ?,
                                is_missing = 0, is_excluded = 0, auto_tag_scanned = 1, updated_at = ?
                            WHERE id = ?
                            """,
                            (
                                next_title,
                                normalize_search_text(next_title),
                                next_author,
                                normalize_search_text(next_author),
                                now,
                                rid,
                            ),
                        )
                        updated += 1
                        continue

                    new_hash = compute_file_sha256(full_path)
                    pixiv_author = extract_pixiv_path_author(rel_path, root_is_pixiv=root_is_pixiv)
                    parsed_title, parsed_author = parse_book_metadata(
                        full_path.stem, rel_path=rel_path, root_is_pixiv=root_is_pixiv
                    )
                    eff_title = row["title"] if row["title_custom"] else parsed_title
                    curr_author = str(row.get("author") or "").strip()
                    eff_author = (
                        row["author"]
                        if (row["author_custom"] or (curr_author and not parsed_author))
                        else parsed_author
                    )
                    if pixiv_author and eff_author and curr_author != eff_author:
                        auto_author_books += 1
                    conn.execute(
                        """
                        UPDATE books
                        SET content_hash = ?,
                            title = ?,
                            title_norm = ?,
                            author = ?,
                            author_norm = ?,
                            filename_norm = ?,
                            folder_norm = ?,
                            file_size = ?,
                            mtime_ns = ?,
                            chapter_count = CASE WHEN ? THEN 0 ELSE chapter_count END,
                            auto_tag_scanned = 1,
                            is_missing = 0,
                            is_excluded = 0,
                            updated_at = ?
                        WHERE id = ?
                        """,
                        (
                            new_hash,
                            eff_title,
                            normalize_search_text(eff_title),
                            eff_author,
                            normalize_search_text(eff_author),
                            normalize_search_text(filename),
                            normalize_search_text(folder_part),
                            size,
                            mtime_ns,
                            1 if (not is_same_stat or force) else 0,
                            now,
                            rid,
                        ),
                    )
                    if ext == ".txt":
                        found_tags = extract_leading_txt_hashtags(full_path)
                        if found_tags:
                            bound, redir = self._bind_extracted_tags_in_conn(
                                conn, rid, found_tags, tag_cache_by_norm, alias_map_by_norm, now
                            )
                            alias_redirected_count += redir
                            if bound > 0:
                                auto_tagged_books += 1

                    if not is_same_stat:
                        cache_invalidated_ids.append(rid)
                        updated += 1
                    else:
                        unchanged += 1
                    continue

                content_hash = compute_file_sha256(full_path)
                pixiv_author = extract_pixiv_path_author(rel_path, root_is_pixiv=root_is_pixiv)
                parsed_title, parsed_author = parse_book_metadata(
                    full_path.stem, rel_path=rel_path, root_is_pixiv=root_is_pixiv
                )

                candidates = orphan_candidates_by_hash.get(content_hash, [])
                matched_orphan = None
                while candidates:
                    cand = candidates.pop(0)
                    if cand["id"] not in claimed_orphan_ids:
                        matched_orphan = cand
                        claimed_orphan_ids.add(cand["id"])
                        break

                if matched_orphan is not None:
                    target_book_id = int(matched_orphan["id"])
                    new_title = matched_orphan["title"] if matched_orphan["title_custom"] else parsed_title
                    prev_orphan_author = str(matched_orphan.get("author") or "").strip()
                    new_author = (
                        matched_orphan["author"]
                        if (matched_orphan["author_custom"] or (prev_orphan_author and not parsed_author))
                        else parsed_author
                    )
                    if pixiv_author and new_author and prev_orphan_author != new_author:
                        auto_author_books += 1
                    conn.execute(
                        """
                        UPDATE books
                        SET rel_path = ?,
                            filename = ?,
                            ext = ?,
                            title = ?,
                            title_norm = ?,
                            author = ?,
                            author_norm = ?,
                            filename_norm = ?,
                            folder_norm = ?,
                            file_size = ?,
                            mtime_ns = ?,
                            auto_tag_scanned = 1,
                            is_missing = 0,
                            is_excluded = 0,
                            updated_at = ?
                        WHERE id = ?
                        """,
                        (
                            rel_path,
                            filename,
                            ext,
                            new_title,
                            normalize_search_text(new_title),
                            new_author,
                            normalize_search_text(new_author),
                            normalize_search_text(filename),
                            normalize_search_text(folder_part),
                            size,
                            mtime_ns,
                            now,
                            target_book_id,
                        ),
                    )
                    if ext == ".txt":
                        found_tags = extract_leading_txt_hashtags(full_path)
                        if found_tags:
                            bound, redir = self._bind_extracted_tags_in_conn(
                                conn, target_book_id, found_tags, tag_cache_by_norm, alias_map_by_norm, now
                            )
                            alias_redirected_count += redir
                            if bound > 0:
                                auto_tagged_books += 1
                    relinked += 1
                else:
                    cur = conn.execute(
                        """
                        INSERT INTO books (
                            content_hash, rel_path, filename, ext,
                            title, title_custom, title_norm,
                            author, author_custom, author_norm,
                            filename_norm, folder_norm,
                            file_size, mtime_ns, auto_tag_scanned,
                            is_missing, is_excluded,
                            created_at, updated_at
                        ) VALUES (?, ?, ?, ?, ?, 0, ?, ?, 0, ?, ?, ?, ?, ?, 1, 0, 0, ?, ?)
                        """,
                        (
                            content_hash,
                            rel_path,
                            filename,
                            ext,
                            parsed_title,
                            normalize_search_text(parsed_title),
                            parsed_author,
                            normalize_search_text(parsed_author),
                            normalize_search_text(filename),
                            normalize_search_text(folder_part),
                            size,
                            mtime_ns,
                            now,
                            now,
                        ),
                    )
                    new_book_id = int(cur.lastrowid)
                    if pixiv_author and parsed_author:
                        auto_author_books += 1
                    if ext == ".txt":
                        found_tags = extract_leading_txt_hashtags(full_path)
                        if found_tags:
                            bound, redir = self._bind_extracted_tags_in_conn(
                                conn, new_book_id, found_tags, tag_cache_by_norm, alias_map_by_norm, now
                            )
                            alias_redirected_count += redir
                            if bound > 0:
                                auto_tagged_books += 1
                    added += 1

            for row_dict in existing_by_path.values():
                rid = int(row_dict["id"])
                if (
                    rid not in excluded_existing_ids
                    and rid not in empty_existing_ids
                    and row_dict["rel_path"] not in disk_files
                    and rid not in claimed_orphan_ids
                    and row_dict["is_missing"] == 0
                ):
                    conn.execute(
                        "UPDATE books SET is_missing = 1, updated_at = ? WHERE id = ?",
                        (now, rid),
                    )
                    marked_missing += 1

            if BookRepository.is_duplicate_tag_sync_enabled_in_conn(conn):
                dup_sync = BookRepository.sync_duplicate_book_tags_in_conn(
                    conn,
                    include_missing_donors=True,
                    sync_missing_author=True,
                    dry_run=False,
                )
                synced_duplicate_books = int(dup_sync["synced_books"])
                synced_duplicate_tag_links = int(dup_sync["added_tag_links"])

        if self.parser is not None and cache_invalidated_ids:
            for bid in cache_invalidated_ids:
                self.parser.invalidate_book_cache(bid)

        finished_at = utc_now_iso()
        duration_ms = int((time.perf_counter() - t0) * 1000)

        return {
            "mode": "force" if force else "incremental",
            "total_on_disk": total_on_disk,
            "added": added,
            "updated": updated,
            "relinked": relinked,
            "unchanged": unchanged,
            "marked_missing": marked_missing,
            "pruned_dirs": pruned_dirs,
            "skipped_excluded_files": skipped_excluded_files,
            "skipped_empty_files": skipped_empty_files,
            "excluded_hidden": excluded_hidden,
            "auto_tagged_books": auto_tagged_books,
            "auto_author_books": auto_author_books,
            "alias_redirected_count": alias_redirected_count,
            "synced_duplicate_books": synced_duplicate_books,
            "synced_duplicate_tag_links": synced_duplicate_tag_links,
            "started_at": started_at,
            "scanned_at": finished_at,
            "duration_ms": duration_ms,
        }
