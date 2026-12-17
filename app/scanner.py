"""Non-blocking background & incremental library scanner with content-fingerprint preservation."""

from __future__ import annotations

import hashlib
import os
import re
import threading
import time
from pathlib import Path
from typing import Any

from app.converter import normalize_search_text
from app.db import Database, utc_now_iso
from app.parser import SUPPORTED_EXTENSIONS, BookParserService


_BRACKET_TITLE_AUTHOR_RE = re.compile(
    r"^\s*《(?P<title>[^》]+)》\s*(?:[-—_\s]*(?:作者[:：\s]*)?(?P<author>[^()（）\[\]【】]{1,24}))?\s*$"
)
_AUTHOR_PREFIX_RE = re.compile(r"^\s*[\[【](?P<author>[^\]】]{1,20})[\]】]\s*(?P<title>.+?)\s*$")
_EXPLICIT_AUTHOR_SUFFIX_RE = re.compile(
    r"^\s*(?P<title>.+?)\s*(?:[（(\[【]?\s*作者[:：\s]+(?P<author>[^)）\]】]{1,24})\s*[)）\]】]?)\s*$"
)


def parse_filename_metadata(stem: str) -> tuple[str, str]:
    cleaned = stem.strip()
    if not cleaned:
        return "未命名文档", ""

    for pattern in (_EXPLICIT_AUTHOR_SUFFIX_RE, _BRACKET_TITLE_AUTHOR_RE, _AUTHOR_PREFIX_RE):
        m = pattern.match(cleaned)
        if m:
            title = (m.group("title") or "").strip(" -—_《》")
            author = (m.group("author") or "").strip(" -—_")
            if title:
                return title, author

    return cleaned.strip("《》 "), ""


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
    """Thread-safe incremental & force library scanner supporting non-blocking async execution."""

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
        """Start a background scan without blocking Web server startup or HTTP responses."""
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
        except Exception as exc:  # pragma: no cover - defensive background reporting
            self._update_state(
                running=False,
                phase="failed",
                finished_at=utc_now_iso(),
                error=str(exc),
            )

    def scan(self, force: bool = False, *, _from_worker: bool = False) -> dict[str, Any]:
        """Execute incremental (or forced full) library scan safely under lock."""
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

        disk_files: dict[str, tuple[Path, int, int, str]] = {}
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if not d.startswith(".")]
            for fname in filenames:
                if fname.startswith(".") or fname.startswith("~$"):
                    continue
                ext = Path(fname).suffix.lower()
                if ext not in SUPPORTED_EXTENSIONS:
                    continue
                full_path = Path(dirpath) / fname
                try:
                    st = full_path.stat()
                except OSError:
                    continue
                rel_path = full_path.relative_to(root).as_posix()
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
        cache_invalidated_ids: list[int] = []

        if force and self.parser is not None:
            self.parser.clear_all_extracted_caches()

        with self.db.session() as conn:
            existing_rows = conn.execute(
                """
                SELECT id, content_hash, rel_path, filename, title, title_custom,
                       author, author_custom, file_size, mtime_ns, is_missing
                FROM books
                """
            ).fetchall()

            existing_by_path: dict[str, dict[str, Any]] = {
                row["rel_path"]: dict(row) for row in existing_rows
            }

            orphan_candidates_by_hash: dict[str, list[dict[str, Any]]] = {}
            for row_dict in existing_by_path.values():
                if row_dict["rel_path"] not in disk_files:
                    orphan_candidates_by_hash.setdefault(row_dict["content_hash"], []).append(row_dict)

            claimed_orphan_ids: set[int] = set()
            now = utc_now_iso()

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
                    is_same_stat = (
                        row["file_size"] == size
                        and row["mtime_ns"] == mtime_ns
                        and row["is_missing"] == 0
                    )
                    if is_same_stat and not force:
                        unchanged += 1
                        continue

                    new_hash = compute_file_sha256(full_path)
                    parsed_title, parsed_author = parse_filename_metadata(full_path.stem)
                    eff_title = row["title"] if row["title_custom"] else parsed_title
                    eff_author = (
                        row["author"]
                        if (row["author_custom"] or (row["author"] and not parsed_author))
                        else parsed_author
                    )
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
                            is_missing = 0,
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
                            row["id"],
                        ),
                    )
                    if not is_same_stat:
                        cache_invalidated_ids.append(int(row["id"]))
                        updated += 1
                    else:
                        unchanged += 1
                    continue

                content_hash = compute_file_sha256(full_path)
                parsed_title, parsed_author = parse_filename_metadata(full_path.stem)

                candidates = orphan_candidates_by_hash.get(content_hash, [])
                matched_orphan = None
                while candidates:
                    cand = candidates.pop(0)
                    if cand["id"] not in claimed_orphan_ids:
                        matched_orphan = cand
                        claimed_orphan_ids.add(cand["id"])
                        break

                if matched_orphan is not None:
                    new_title = matched_orphan["title"] if matched_orphan["title_custom"] else parsed_title
                    new_author = (
                        matched_orphan["author"]
                        if (matched_orphan["author_custom"] or (matched_orphan["author"] and not parsed_author))
                        else parsed_author
                    )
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
                            is_missing = 0,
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
                            matched_orphan["id"],
                        ),
                    )
                    relinked += 1
                else:
                    conn.execute(
                        """
                        INSERT INTO books (
                            content_hash, rel_path, filename, ext,
                            title, title_custom, title_norm,
                            author, author_custom, author_norm,
                            filename_norm, folder_norm,
                            file_size, mtime_ns, is_missing,
                            created_at, updated_at
                        ) VALUES (?, ?, ?, ?, ?, 0, ?, ?, 0, ?, ?, ?, ?, ?, 0, ?, ?)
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
                    added += 1

            for row_dict in existing_by_path.values():
                if (
                    row_dict["rel_path"] not in disk_files
                    and row_dict["id"] not in claimed_orphan_ids
                    and row_dict["is_missing"] == 0
                ):
                    conn.execute(
                        "UPDATE books SET is_missing = 1, updated_at = ? WHERE id = ?",
                        (now, row_dict["id"]),
                    )
                    marked_missing += 1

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
            "started_at": started_at,
            "scanned_at": finished_at,
            "duration_ms": duration_ms,
        }
