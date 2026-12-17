"""Lightweight on-demand library scanner with content-fingerprint rename/move preservation."""

from __future__ import annotations

import hashlib
import os
import re
from pathlib import Path
from typing import Any

from app.converter import normalize_search_text
from app.db import Database, utc_now_iso
from app.parser import SUPPORTED_EXTENSIONS


# Conservative filename metadata patterns (e.g. "《三体》作者：刘慈欣", "[刘慈欣] 时间移民")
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
    def __init__(self, db: Database, novels_dir: Path) -> None:
        self.db = db
        self.novels_dir = novels_dir

    def scan(self) -> dict[str, Any]:
        """Scan library directory incrementally and preserve metadata across file moves/renames."""
        self.novels_dir.mkdir(parents=True, exist_ok=True)
        root = self.novels_dir.resolve()

        disk_files: dict[str, tuple[Path, int, int, str]] = {}
        for dirpath, dirnames, filenames in os.walk(root):
            # Skip hidden directories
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

        added = 0
        updated = 0
        relinked = 0
        unchanged = 0
        marked_missing = 0
        now = utc_now_iso()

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

            # Candidate books whose old paths are no longer present on disk (renamed, moved, or deleted)
            orphan_candidates_by_hash: dict[str, list[dict[str, Any]]] = {}
            for row_dict in existing_by_path.values():
                if row_dict["rel_path"] not in disk_files:
                    orphan_candidates_by_hash.setdefault(row_dict["content_hash"], []).append(row_dict)

            claimed_orphan_ids: set[int] = set()

            for rel_path, (full_path, size, mtime_ns, ext) in sorted(disk_files.items()):
                filename = full_path.name
                folder_part = str(Path(rel_path).parent.as_posix())
                if folder_part == ".":
                    folder_part = ""

                if rel_path in existing_by_path:
                    row = existing_by_path[rel_path]
                    if row["file_size"] == size and row["mtime_ns"] == mtime_ns and row["is_missing"] == 0:
                        unchanged += 1
                        continue

                    new_hash = compute_file_sha256(full_path)
                    conn.execute(
                        """
                        UPDATE books
                        SET content_hash = ?,
                            file_size = ?,
                            mtime_ns = ?,
                            is_missing = 0,
                            updated_at = ?
                        WHERE id = ?
                        """,
                        (new_hash, size, mtime_ns, now, row["id"]),
                    )
                    updated += 1
                    continue

                # New path on disk: compute content fingerprint and check if it is a moved/renamed book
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

            # Soft-mark any remaining missing files so temporary unmounts or external moves don't lose tags/bookmarks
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

        return {
            "total_on_disk": len(disk_files),
            "added": added,
            "updated": updated,
            "relinked": relinked,
            "unchanged": unchanged,
            "marked_missing": marked_missing,
            "scanned_at": now,
        }
