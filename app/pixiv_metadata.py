"""Automatic author extraction from Pixiv / P站 directory paths and filename metadata."""

from __future__ import annotations

import re
from typing import Iterable

from app.converter import normalize_search_text


# Match 'P站' / 'p站' (avoiding English words ending in 'p' like 'vip站'/'ftp站点') or 'pixiv' (any case)
_PIXIV_MARKER_RE = re.compile(r"(?:(?<![a-zA-Z])p\s*站(?!点)|pixiv)", re.IGNORECASE)

# Explicit author patterns in filename stem
_BRACKET_TITLE_AUTHOR_RE = re.compile(
    r"^\s*《(?P<title>[^》]+)》\s*(?:[-—_\s]*(?:作者[:：\s]*)?(?P<author>[^()（）\[\]【】]{1,24}))?\s*$"
)
_EXPLICIT_BRACKET_TITLE_AUTHOR_RE = re.compile(
    r"^\s*《(?P<title>[^》]+)》\s*[-—_\s]*作者[:：\s]+(?P<author>[^()（）\[\]【】]{1,24})\s*$"
)
_AUTHOR_PREFIX_RE = re.compile(r"^\s*[\[【](?P<author>[^\]】]{1,20})[\]】]\s*(?P<title>.+?)\s*$")
_EXPLICIT_AUTHOR_SUFFIX_RE = re.compile(
    r"^\s*(?P<title>.+?)\s*(?:[（(\[【]?\s*作者[:：\s]+(?P<author>[^)）\]】]{1,24})\s*[)）\]】]?)\s*$"
)
_LEADING_NUMERIC_WORK_ID_RE = re.compile(
    r"^\s*(?:[\[【(（]\s*(?:id[:：=\s]*|pixiv[:：=\s]*)?\d{4,14}\s*[\]】)）])\s*(?P<title>.+?)\s*$",
    re.IGNORECASE,
)

# Inline "[P站] 作者名" / "P站-作者名" / "作者名 (P站)" patterns on a single folder segment
_INLINE_PIXIV_PREFIX_RE = re.compile(
    r"^\s*(?:"
    r"[\[【(（]\s*(?:p\s*站|pixiv)(?:小说|小說|作品|合集|整理)?\s*[\]】)）]\s*[-—_\s]*|"
    r"(?:p\s*站|pixiv)\s*[-—_:]+\s*"
    r")(?P<author>.+?)\s*$",
    re.IGNORECASE,
)
_INLINE_PIXIV_SUFFIX_RE = re.compile(
    r"^\s*(?P<author>.+?)\s*(?:"
    r"[-—_\s]*[\[【(（]\s*(?:p\s*站|pixiv)(?:小说|小說|作品|作者)?\s*[\]】)）]|"
    r"\s*[-—_]+\s*(?:p\s*站|pixiv)"
    r")\s*$",
    re.IGNORECASE,
)

# Downloader UID cleanup patterns on author folder names:
# e.g. "白川凛 (12345678)", "[12345678] 白川凛", "12345678_白川凛", "白川凛_uid123456"
_AUTHOR_PREFIX_LABEL_RE = re.compile(
    r"^\s*(?:[\[【(（]\s*作者\s*[\]】)）]|作者\s*[:：])\s*"
)
_TRAILING_BRACKET_UID_RE = re.compile(
    r"\s*[\[【(（]\s*(?:(?:uid|id|user|pixiv)\s*[:：=_#-]?\s*\d{3,14}|\d{4,14})\s*[\]】)）]\s*$",
    re.IGNORECASE,
)
_LEADING_BRACKET_UID_RE = re.compile(
    r"^\s*[\[【(（]\s*(?:(?:uid|id|user|pixiv)\s*[:：=_#-]?\s*\d{3,14}|\d{4,14})\s*[\]】)）]\s*[-—_\s]*",
    re.IGNORECASE,
)
_LEADING_DELIM_UID_RE = re.compile(
    r"^\s*(?:(?:uid|id|user)\s*[:：_-]?\s*\d{3,14}|\d{5,14})\s*[-—_\s]+\s*",
    re.IGNORECASE,
)
_TRAILING_DELIM_UID_RE = re.compile(
    r"\s*[-—_\s]+\s*(?:(?:uid|id|user)\s*[:：_-]?\s*\d{3,14}|\d{5,14})\s*$",
    re.IGNORECASE,
)

# Date / year organizational folders such as "2025", "2026年", "2026-05", "202605"
_DATE_BUCKET_RE = re.compile(
    r"^(?:19|20)\d{2}(?:[-_./年]?(?:0?[1-9]|1[0-2])(?:[-_./月]?(?:0?[1-9]|[12]\d|3[01])日?)?|年)?$"
)

# Normalized (Simplified + lowercase) non-author organizational bucket directory names
_GENERIC_BUCKET_NORMS: frozenset[str] = frozenset(
    {
        "小说",
        "文库",
        "作品",
        "作品集",
        "文档",
        "书籍",
        "书库",
        "合集",
        "总集",
        "整理",
        "已整理",
        "未整理",
        "待整理",
        "已读",
        "未读",
        "在读",
        "完结",
        "已完结",
        "未完结",
        "连载",
        "连载中",
        "长篇",
        "中篇",
        "短篇",
        "短篇集",
        "单篇",
        "散篇",
        "杂篇",
        "杂项",
        "未分类",
        "分类",
        "其他",
        "其它",
        "精选",
        "收藏",
        "推荐",
        "归档",
        "备份",
        "下载",
        "搬运",
        "作者",
        "作者合集",
        "按作者",
        "关注",
        "关注作者",
        "原创",
        "同人",
        "二创",
        "中文",
        "日文",
        "原文",
        "译文",
        "翻译",
        "汉化",
        "精校",
        "txt",
        "doc",
        "docx",
        "novel",
        "novels",
        "book",
        "books",
        "fiction",
        "story",
        "stories",
        "series",
        "author",
        "authors",
        "user",
        "users",
        "favorite",
        "favorites",
        "bookmark",
        "bookmarks",
        "download",
        "downloads",
        "archive",
        "archives",
        "backup",
        "backups",
        "collection",
        "collections",
        "misc",
        "other",
        "others",
        "unsorted",
        "unorganized",
        "organized",
        "temp",
        "tmp",
        "new",
    }
)


def has_pixiv_marker(text: str) -> bool:
    """Return True if a path or folder segment contains a P站 / Pixiv marker."""
    if not text:
        return False
    return bool(_PIXIV_MARKER_RE.search(text))


def _is_generic_bucket_dir(segment: str) -> bool:
    """Return True if segment is a generic organizational/date bucket rather than an author name."""
    cleaned = segment.strip(" \t\u3000-_—·.[]【】()（）")
    if not cleaned:
        return True
    if _DATE_BUCKET_RE.match(cleaned):
        return True
    norm = normalize_search_text(cleaned).strip(" -_—·.[]【】()（）")
    if not norm:
        return True
    if _DATE_BUCKET_RE.match(norm):
        return True
    return norm in _GENERIC_BUCKET_NORMS


def clean_pixiv_author_folder_name(raw_folder: str) -> str:
    """Clean downloader UIDs and wrapper labels from an author folder name while preserving pen names."""
    s = (raw_folder or "").strip()
    if not s:
        return ""

    s = _AUTHOR_PREFIX_LABEL_RE.sub("", s).strip()

    # If the author folder also carries a trailing/leading (P站)/(Pixiv) tag, strip it safely
    m_suf = _INLINE_PIXIV_SUFFIX_RE.match(s)
    if m_suf and m_suf.group("author").strip():
        s = m_suf.group("author").strip()
    else:
        m_pre = _INLINE_PIXIV_PREFIX_RE.match(s)
        if m_pre and m_pre.group("author").strip():
            s = m_pre.group("author").strip()

    for uid_re in (
        _TRAILING_BRACKET_UID_RE,
        _LEADING_BRACKET_UID_RE,
        _LEADING_DELIM_UID_RE,
        _TRAILING_DELIM_UID_RE,
    ):
        candidate = uid_re.sub("", s).strip(" \t-_—")
        if candidate:
            s = candidate

    s = s.strip(" \t\u3000")
    if not s or has_pixiv_marker(s) or _is_generic_bucket_dir(s):
        return ""
    return s[:64]


def _extract_inline_pixiv_author(segment: str, *, allow_prefix: bool) -> str:
    """Extract author from a single combined folder name like '白川凛 (P站)' or '[P站] 白川凛'."""
    m_suf = _INLINE_PIXIV_SUFFIX_RE.match(segment)
    if m_suf:
        cleaned = clean_pixiv_author_folder_name(m_suf.group("author"))
        if cleaned:
            return cleaned

    if allow_prefix:
        m_pre = _INLINE_PIXIV_PREFIX_RE.match(segment)
        if m_pre:
            cleaned = clean_pixiv_author_folder_name(m_pre.group("author"))
            if cleaned:
                return cleaned

    return ""


def _split_rel_dir_parts(rel_path: str) -> list[str]:
    norm = (rel_path or "").replace("\\", "/").strip("/")
    if not norm:
        return []
    parts = [p.strip() for p in norm.split("/") if p.strip() and p.strip() != "."]
    if len(parts) <= 1:
        return []
    return parts[:-1]


def extract_pixiv_path_author(rel_path: str, *, root_is_pixiv: bool = False) -> str:
    """Extract author name from directory hierarchy for files whose path contains P站 or Pixiv.

    Supported folder layouts:
    - P站/<作者名>/小说.txt
    - 书库/P站小说/<作者名 (123456)>/小说.txt
    - PIXIV/<123456_作者名>/系列子目录/小说.txt
    - P站/已整理/<作者名>/小说.txt (skips generic organizational/date buckets)
    - [P站] <作者名>/小说.txt or <作者名> (P站)/系列/小说.txt
    """
    dir_parts = _split_rel_dir_parts(rel_path)
    if not dir_parts:
        return ""

    marker_indices = [idx for idx, seg in enumerate(dir_parts) if has_pixiv_marker(seg)]
    if not marker_indices and not root_is_pixiv:
        return ""

    if marker_indices:
        first_idx = marker_indices[0]
        first_seg = dir_parts[first_idx]
        # Trailing tag like "白川凛 (P站)/系列/小说.txt" directly names the author on that folder
        inline_trailing = _extract_inline_pixiv_author(first_seg, allow_prefix=False)
        if inline_trailing:
            return inline_trailing
        cand_idx = first_idx + 1
    else:
        cand_idx = 0

    # Walk down past nested P站/Pixiv container dirs and generic organizational/date buckets
    while cand_idx < len(dir_parts):
        seg = dir_parts[cand_idx]
        if has_pixiv_marker(seg):
            inline_here = _extract_inline_pixiv_author(
                seg,
                allow_prefix=(cand_idx == len(dir_parts) - 1),
            )
            if inline_here:
                return inline_here
            cand_idx += 1
            continue
        if _is_generic_bucket_dir(seg):
            cand_idx += 1
            continue
        return clean_pixiv_author_folder_name(seg)

    # No non-bucket child folder below marker: check if the deepest marker folder itself is "[P站] 作者名"
    if marker_indices:
        last_marker_seg = dir_parts[marker_indices[-1]]
        inline_leaf = _extract_inline_pixiv_author(last_marker_seg, allow_prefix=True)
        if inline_leaf:
            return inline_leaf

    return ""


def parse_filename_metadata(stem: str) -> tuple[str, str]:
    """Parse (title, author) purely from a file stem."""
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


def parse_book_metadata(
    stem: str,
    *,
    rel_path: str = "",
    root_is_pixiv: bool = False,
) -> tuple[str, str]:
    """Parse (title, author) combining filename conventions and Pixiv / P站 author-folder structure."""
    pixiv_author = extract_pixiv_path_author(rel_path, root_is_pixiv=root_is_pixiv) if (rel_path or root_is_pixiv) else ""
    if not pixiv_author:
        return parse_filename_metadata(stem)

    cleaned = stem.strip()
    if not cleaned:
        return "未命名文档", pixiv_author

    # Respect explicit "作者：..." annotation in filename if present
    for explicit_re in (_EXPLICIT_AUTHOR_SUFFIX_RE, _EXPLICIT_BRACKET_TITLE_AUTHOR_RE):
        m_exp = explicit_re.match(cleaned)
        if m_exp:
            exp_title = (m_exp.group("title") or "").strip(" -—_《》")
            exp_author = (m_exp.group("author") or "").strip(" -—_")
            if exp_title:
                return exp_title, (exp_author or pixiv_author)

    # Strip leading numeric Pixiv work ID like "[98765432] 群星回响"
    m_num = _LEADING_NUMERIC_WORK_ID_RE.match(cleaned)
    if m_num:
        num_title = (m_num.group("title") or "").strip(" -—_《》")
        if num_title:
            return num_title, pixiv_author

    # If leading bracket equals the folder author ("[白川凛] 群星回响"), strip the redundant author prefix
    m_pre = _AUTHOR_PREFIX_RE.match(cleaned)
    if m_pre:
        pre_author = (m_pre.group("author") or "").strip(" -—_")
        pre_title = (m_pre.group("title") or "").strip(" -—_《》")
        if pre_title and normalize_search_text(pre_author) == normalize_search_text(pixiv_author):
            return pre_title, pixiv_author

    # Strip outer 《》 only when the entire stem is wrapped as 《书名》 without trailing suffix
    if cleaned.startswith("《") and cleaned.endswith("》") and cleaned.count("《") == 1 and cleaned.count("》") == 1:
        inner = cleaned[1:-1].strip()
        if inner:
            return inner, pixiv_author

    return cleaned, pixiv_author


def iter_pixiv_backfill_updates(rows: Iterable[dict[str, object]]) -> list[tuple[str, str, str, str, int]]:
    """Compute (title, title_norm, author, author_norm, book_id) updates for non-custom Pixiv rows."""
    updates: list[tuple[str, str, str, str, int]] = []
    for row in rows:
        if int(row.get("author_custom") or 0) != 0:
            continue
        rel_path = str(row.get("rel_path") or "")
        pixiv_author = extract_pixiv_path_author(rel_path)
        if not pixiv_author:
            continue

        filename = str(row.get("filename") or "")
        dot_idx = filename.rfind(".")
        stem = filename[:dot_idx] if dot_idx > 0 else filename
        parsed_title, parsed_author = parse_book_metadata(stem, rel_path=rel_path)
        if not parsed_author:
            continue

        curr_author = str(row.get("author") or "").strip()
        curr_title = str(row.get("title") or "")
        title_custom = int(row.get("title_custom") or 0) != 0
        next_title = curr_title if title_custom else parsed_title

        if curr_author != parsed_author or (not title_custom and curr_title != next_title):
            updates.append(
                (
                    next_title,
                    normalize_search_text(next_title),
                    parsed_author,
                    normalize_search_text(parsed_author),
                    int(row["id"]),
                )
            )
    return updates
