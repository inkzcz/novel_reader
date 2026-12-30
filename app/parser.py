"""Streaming on-demand chapter parser, leading #tag extractor, empty-file detector, and preview reader."""

from __future__ import annotations

import codecs
import json
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from docx import Document

from app.db import Database, parse_tag_category, utc_now_iso


PARSER_VERSION = 2
SUPPORTED_EXTENSIONS = {".txt", ".docx", ".doc"}

SOFT_SPLIT_BYTES = 36 * 1024
MAX_CHAPTER_BYTES = 54 * 1024

_CHAPTER_PATTERNS = [
    re.compile(
        r"^\s*(?:正文\s*)?第\s*[零一二三四五六七八九十百千万两〇0-9]+\s*[章节回卷集部篇幕季]"
        r"(?:[\s:：、.\-—_].{0,55}|$)"
    ),
    re.compile(
        r"^\s*(?:楔子|序章|序言|序幕|引子|前言|尾声|后记|终章|终幕|大结局"
        r"|番外(?:\s*[零一二三四五六七八九十百0-9]+|[\s:：、.\-—_].{0,45})?)\s*$"
    ),
    re.compile(
        r"^\s*(?:Chapter|CHAPTER|Section|SECTION|Part|PART|卷)\s*[0-9IVXLCDM]+"
        r"(?:[\s:：、.\-—_].{0,55}|$)"
    ),
    re.compile(r"^\s*[【\[（(]?\s*[0-9]{1,4}\s*[】\]）)、.]\s*[^。！？；，,”\"'’]{1,36}\s*$"),
]

_FORUM_NOTICE_LINE_PATTERNS = [
    re.compile(
        r"^\s*[\[【（(]?\s*(?:本帖|此帖|该帖|帖子|本文)?最后由\s*.{1,40}?\s*于\s*"
        r"[0-9]{2,4}[-/年.][0-9]{1,2}[-/月.][0-9]{1,2}.*?(?:编辑|修改)\s*[\]】）)]?\s*$"
    ),
    re.compile(
        r"^\s*[\[【（(]?\s*(?:版主|管理员|系统|审核|版务)(?:提示|通知|公告|编辑|审核|说明|按)[:：]\s*.{0,90}$"
    ),
    re.compile(
        r"^\s*[\[【（(]?\s*(?:本帖|此帖|本主题|本内容|本文)已(?:经|通过|由)?(?:管理员|版主|系统)?审核(?:通过)?\s*[\]】）)]?\s*$"
    ),
    re.compile(
        r"^\s*[\[【（(]?\s*(?:附件下载|上传的附件|登录/注册后可看大图|下载次数[:：]\s*\d+)\s*[\]】）)]?\s*$"
    ),
]

_BBCODE_TAG_RE = re.compile(
    r"\[/?(?:align|size|color|backcolor|font|b|i|u|s|url|img|quote|code|table|tr|td|p|hr|hide|free)"
    r"(?:=[^\]]{0,64})?\]",
    re.IGNORECASE,
)

# Leading TXT #tag recognition patterns (e.g. "标签：#科幻，#推理" / "Tag:#SciFi #太空")
_TAG_LINE_HEADER_RE = re.compile(
    r"^\s*[\[【（(]?\s*(?:标签|標籤|tag|tags|关键词|關鍵詞)\s*[\]】）)]?\s*[:：]?\s*(?P<body>.+?)\s*$",
    re.IGNORECASE,
)
_PURE_HASHTAG_LINE_RE = re.compile(
    r"^\s*#[^\s#，,、；;|/]+(?:[\s，,、；;|/]+#[^\s#，,、；;|/]+)*\s*$"
)
_HASHTAG_TOKEN_RE = re.compile(r"#([^\s#，,、；;。！？!?\"'“”‘’（）()\[\]【】<>《》|/\\]{1,36})")


@dataclass(frozen=True)
class ChapterMeta:
    index: int
    title: str
    start: int
    end: int
    char_estimate: int


def is_chapter_heading(line: str) -> bool:
    stripped = line.strip()
    if not stripped or len(stripped) > 68:
        return False
    return any(pattern.match(stripped) for pattern in _CHAPTER_PATTERNS)


def clean_forum_line(line: str, enable_filter: bool = True) -> str | None:
    """Clean a single paragraph/line; return None if it is a forum edit/moderation metadata line."""
    text = line.replace("\u3000", " ").replace("\r", "").strip()
    if not text:
        return ""
    if enable_filter:
        text = _BBCODE_TAG_RE.sub("", text).strip()
        if not text:
            return None
        for pattern in _FORUM_NOTICE_LINE_PATTERNS:
            if pattern.match(text):
                return None
    return text


def detect_txt_encoding(file_path: Path) -> str:
    """Detect encoding among UTF-8-BOM, UTF-16LE/BE, UTF-8, and GB18030 without loading the full file."""
    file_size = file_path.stat().st_size
    if file_size == 0:
        return "utf-8"

    with file_path.open("rb") as f:
        head = f.read(min(65536, file_size))
        if head.startswith(codecs.BOM_UTF8):
            return "utf-8-sig"
        if head.startswith(codecs.BOM_UTF16_LE):
            return "utf-16-le"
        if head.startswith(codecs.BOM_UTF16_BE):
            return "utf-16-be"

        if not _is_valid_utf8_chunk(head, is_eof=(len(head) == file_size)):
            return "gb18030"

        if file_size > 131072:
            mid_offset = file_size // 2
            f.seek(mid_offset)
            mid_raw = f.read(min(65536, file_size - mid_offset))
            idx = 0
            while idx < len(mid_raw) and idx < 4 and (mid_raw[idx] & 0xC0) == 0x80:
                idx += 1
            if not _is_valid_utf8_chunk(mid_raw[idx:], is_eof=(mid_offset + len(mid_raw) == file_size)):
                return "gb18030"

    return "utf-8"


def _decode_head_bytes(raw: bytes, is_eof: bool) -> tuple[str, str]:
    if raw.startswith(codecs.BOM_UTF8):
        return raw[3:].decode("utf-8", errors="ignore"), "utf-8-sig"
    if raw.startswith(codecs.BOM_UTF16_LE):
        return raw[2:].decode("utf-16-le", errors="ignore"), "utf-16-le"
    if raw.startswith(codecs.BOM_UTF16_BE):
        return raw[2:].decode("utf-16-be", errors="ignore"), "utf-16-be"
    if _is_valid_utf8_chunk(raw, is_eof=is_eof):
        return raw.decode("utf-8", errors="ignore"), "utf-8"
    return raw.decode("gb18030", errors="ignore"), "gb18030"


def _is_valid_utf8_chunk(chunk: bytes, is_eof: bool) -> bool:
    decoder = codecs.getincrementaldecoder("utf-8")("strict")
    try:
        decoder.decode(chunk, final=is_eof)
        return True
    except UnicodeDecodeError:
        return False


def has_effective_content(file_path: Path, file_size: int, ext: str, filter_forum_lines: bool = True) -> bool:
    """Return False for 0B files or small files containing zero effective readable text."""
    if file_size <= 0:
        return False

    if ext == ".txt" and file_size <= 4096:
        try:
            raw = file_path.read_bytes()
        except OSError:
            return False
        text, _ = _decode_head_bytes(raw, is_eof=True)
        for line in text.splitlines():
            cleaned = clean_forum_line(line, enable_filter=filter_forum_lines)
            if cleaned:
                return True
        return False

    if ext == ".docx" and file_size <= 32768:
        try:
            doc = Document(str(file_path))
            for para in doc.paragraphs:
                if para.text and para.text.strip():
                    return True
            for tbl in doc.tables:
                for row in tbl.rows:
                    for cell in row.cells:
                        if cell.text and cell.text.strip():
                            return True
            return False
        except Exception:
            return True

    return True


def extract_leading_txt_hashtags(
    file_path: Path,
    *,
    max_non_empty_lines: int = 15,
    max_chars: int = 1000,
) -> list[str]:
    """Extract #tags from the opening lines/1000 chars of a .txt file without modifying the source."""
    try:
        st_size = file_path.stat().st_size
        if st_size <= 0:
            return []
        with file_path.open("rb") as f:
            head_bytes = f.read(min(8192, st_size))
    except OSError:
        return []

    decoded, _ = _decode_head_bytes(head_bytes, is_eof=(len(head_bytes) == st_size))
    if not decoded:
        return []

    discovered: list[str] = []
    seen_lower: set[str] = set()
    non_empty_seen = 0
    chars_seen = 0

    for raw_line in decoded.splitlines():
        line = raw_line.replace("\u3000", " ").strip()
        if not line:
            continue

        non_empty_seen += 1
        if non_empty_seen > max_non_empty_lines or chars_seen >= max_chars:
            break
        chars_seen += len(line)

        candidate_segment: str | None = None
        m_header = _TAG_LINE_HEADER_RE.match(line)
        if m_header and "#" in m_header.group("body"):
            candidate_segment = m_header.group("body")
        elif _PURE_HASHTAG_LINE_RE.match(line):
            candidate_segment = line

        if not candidate_segment:
            continue

        for raw_tok in _HASHTAG_TOKEN_RE.findall(candidate_segment):
            cleaned_tok = raw_tok.strip(" :：-—_.")
            if not cleaned_tok or cleaned_tok.isdigit():
                continue
            parsed_name, _ = parse_tag_category(cleaned_tok)
            if not parsed_name or len(parsed_name) > 48:
                continue
            key = parsed_name.casefold()
            if key not in seen_lower:
                seen_lower.add(key)
                discovered.append(parsed_name)

    return discovered


def _is_pure_tag_metadata_line(line: str) -> bool:
    if _TAG_LINE_HEADER_RE.match(line) and "#" in line:
        return True
    if _PURE_HASHTAG_LINE_RE.match(line):
        return True
    return False


def _stream_index_utf8_or_gb_file(
    target_path: Path,
    encoding: str,
    filter_forum_lines: bool,
) -> list[dict[str, Any]]:
    """Build byte-offset chapter index in a single streaming pass with minimal memory."""
    chapters: list[dict[str, Any]] = []

    current_title = "开始"
    current_start = 0
    current_chars = 0
    has_content_in_current = False
    found_explicit_heading = False
    auto_part_counter = 1

    offset = 0
    with target_path.open("rb") as f:
        if encoding == "utf-8-sig":
            bom = f.read(3)
            if bom == codecs.BOM_UTF8:
                offset = 3
                current_start = 3
            else:
                f.seek(0)
            decode_enc = "utf-8"
        else:
            decode_enc = encoding

        while True:
            raw_line = f.readline()
            if not raw_line:
                break
            line_start = offset
            line_end = offset + len(raw_line)
            offset = line_end

            decoded = raw_line.decode(decode_enc, errors="replace")
            cleaned = clean_forum_line(decoded, enable_filter=filter_forum_lines)
            if not cleaned:
                continue

            if is_chapter_heading(cleaned):
                found_explicit_heading = True
                if has_content_in_current and line_start > current_start:
                    chapters.append(
                        {
                            "index": len(chapters),
                            "title": current_title,
                            "start": current_start,
                            "end": line_start,
                            "char_estimate": max(1, current_chars),
                        }
                    )
                current_title = cleaned[:80]
                current_start = line_start
                current_chars = len(cleaned)
                has_content_in_current = True
                auto_part_counter = 1
                continue

            has_content_in_current = True
            current_chars += len(cleaned)
            span_bytes = line_end - current_start

            if span_bytes >= MAX_CHAPTER_BYTES or (not found_explicit_heading and span_bytes >= SOFT_SPLIT_BYTES):
                if not found_explicit_heading:
                    seg_title = f"第 {len(chapters) + 1} 节"
                elif auto_part_counter == 1:
                    seg_title = current_title
                else:
                    seg_title = f"{current_title}（{auto_part_counter}）"

                chapters.append(
                    {
                        "index": len(chapters),
                        "title": seg_title,
                        "start": current_start,
                        "end": line_end,
                        "char_estimate": max(1, current_chars),
                    }
                )
                auto_part_counter += 1
                if found_explicit_heading:
                    base_title = re.sub(r"（\d+）$", "", current_title)
                    current_title = f"{base_title}（{auto_part_counter}）"
                else:
                    current_title = f"第 {len(chapters) + 1} 节"
                current_start = line_end
                current_chars = 0
                has_content_in_current = False

    if has_content_in_current and offset > current_start:
        if not found_explicit_heading and len(chapters) == 0:
            final_title = "正文"
        elif not found_explicit_heading:
            final_title = f"第 {len(chapters) + 1} 节"
        else:
            final_title = current_title
        chapters.append(
            {
                "index": len(chapters),
                "title": final_title,
                "start": current_start,
                "end": offset,
                "char_estimate": max(1, current_chars),
            }
        )

    if not chapters:
        chapters.append(
            {
                "index": 0,
                "title": "正文",
                "start": 0,
                "end": offset,
                "char_estimate": 0,
            }
        )

    return chapters


def _transcode_utf16_to_cache(src_path: Path, encoding: str, dest_txt_path: Path) -> None:
    dest_txt_path.parent.mkdir(parents=True, exist_ok=True)
    with src_path.open("r", encoding=encoding, errors="replace") as src, dest_txt_path.open(
        "w", encoding="utf-8", newline="\n"
    ) as dst:
        while True:
            chunk = src.read(32768)
            if not chunk:
                break
            dst.write(chunk)


def _extract_docx_to_cache(src_path: Path, dest_txt_path: Path) -> None:
    dest_txt_path.parent.mkdir(parents=True, exist_ok=True)
    doc = Document(str(src_path))
    with dest_txt_path.open("w", encoding="utf-8", newline="\n") as out:
        section_idx = 0
        for para in doc.paragraphs:
            text = para.text.strip()
            if not text:
                continue
            style_name = (para.style.name if para.style and para.style.name else "").lower()
            if ("heading" in style_name or "标题" in style_name) and not is_chapter_heading(text) and len(text) <= 60:
                section_idx += 1
                out.write(f"第{section_idx}节 {text}\n")
            else:
                out.write(text + "\n")


def _strip_simple_rtf(raw_bytes: bytes) -> str:
    text = raw_bytes.decode("latin1", errors="ignore")
    out_bytes = bytearray()
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch == "\\":
            if i + 3 < n and text[i + 1] == "'":
                hex_part = text[i + 2 : i + 4]
                try:
                    out_bytes.append(int(hex_part, 16))
                    i += 4
                    continue
                except ValueError:
                    pass
            m = re.match(r"\\([a-zA-Z]+)(-?\d+)? ?", text[i:])
            if m:
                word = m.group(1).lower()
                if word in {"par", "line", "sect"}:
                    out_bytes.extend(b"\n")
                i += len(m.group(0))
                continue
            i += 2
            continue
        if ch in "{}":
            i += 1
            continue
        out_bytes.append(ord(ch))
        i += 1

    for enc in ("utf-8", "gb18030"):
        try:
            return bytes(out_bytes).decode(enc)
        except UnicodeDecodeError:
            continue
    return bytes(out_bytes).decode("gb18030", errors="replace")


def _extract_doc_to_cache(src_path: Path, dest_txt_path: Path) -> None:
    dest_txt_path.parent.mkdir(parents=True, exist_ok=True)
    with src_path.open("rb") as f:
        magic = f.read(8)

    if magic.startswith(b"PK\x03\x04"):
        _extract_docx_to_cache(src_path, dest_txt_path)
        return

    extracted_text: str | None = None

    if magic.startswith(b"\xd0\xcf\x11\xe0"):
        antiword_bin = shutil.which("antiword")
        if antiword_bin:
            proc = subprocess.run(
                [antiword_bin, "-m", "UTF-8.txt", "-w", "0", str(src_path)],
                capture_output=True,
                timeout=30,
                check=False,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                extracted_text = proc.stdout.decode("utf-8", errors="replace")

        if not extracted_text:
            catdoc_bin = shutil.which("catdoc")
            if catdoc_bin:
                proc = subprocess.run(
                    [catdoc_bin, "-d", "utf-8", "-w", str(src_path)],
                    capture_output=True,
                    timeout=30,
                    check=False,
                )
                if proc.returncode == 0 and proc.stdout.strip():
                    extracted_text = proc.stdout.decode("utf-8", errors="replace")

        if not extracted_text:
            raise RuntimeError(
                "无法解析该 .doc 文件：请确认容器或系统中已安装 antiword / catdoc，或文件未损坏。"
            )
    elif magic.startswith(b"{\\rtf"):
        catdoc_bin = shutil.which("catdoc")
        if catdoc_bin:
            proc = subprocess.run(
                [catdoc_bin, "-d", "utf-8", str(src_path)],
                capture_output=True,
                timeout=30,
                check=False,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                extracted_text = proc.stdout.decode("utf-8", errors="replace")
        if not extracted_text:
            extracted_text = _strip_simple_rtf(src_path.read_bytes())
    else:
        enc = detect_txt_encoding(src_path)
        extracted_text = src_path.read_text(encoding=enc, errors="replace")

    with dest_txt_path.open("w", encoding="utf-8", newline="\n") as out:
        for line in extracted_text.splitlines():
            stripped = line.strip()
            if stripped:
                out.write(stripped + "\n")


class BookParserService:
    """Manages SQLite-persisted chapter indices, extracted text caches, previews, and slice reading."""

    def __init__(self, db: Database, novels_dir: Path, cache_dir: Path, filter_forum_lines: bool = True) -> None:
        self.db = db
        self.novels_dir = novels_dir
        self.cache_dir = cache_dir
        self.filter_forum_lines = filter_forum_lines
        self.cache_dir.mkdir(parents=True, exist_ok=True)

    def resolve_book_path(self, rel_path: str) -> Path:
        full_path = (self.novels_dir / rel_path).resolve()
        novels_root = self.novels_dir.resolve()
        if full_path != novels_root and novels_root not in full_path.parents:
            raise ValueError("Invalid relative book path outside library root.")
        return full_path

    def cached_content_path(self, book_id: int) -> Path:
        return self.cache_dir / f"book_{book_id}.content.txt"

    def invalidate_book_cache(self, book_id: int) -> None:
        cached_txt = self.cached_content_path(book_id)
        if cached_txt.exists():
            try:
                cached_txt.unlink()
            except OSError:
                pass
        with self.db.session() as conn:
            conn.execute("DELETE FROM chapter_indices WHERE book_id = ?", (book_id,))

    def clear_all_extracted_caches(self) -> int:
        cleared = 0
        if self.cache_dir.exists():
            for p in self.cache_dir.glob("book_*.content.txt"):
                try:
                    p.unlink()
                    cleared += 1
                except OSError:
                    pass
        with self.db.session() as conn:
            cur = conn.execute("DELETE FROM chapter_indices")
            cleared = max(cleared, cur.rowcount)
        return cleared

    def read_book_preview(self, book_id: int, rel_path: str, max_chars: int = 1800) -> dict[str, Any]:
        """Read a fast ~1500-2000 character opening preview without indexing or loading the entire file."""
        try:
            file_path = self.resolve_book_path(rel_path)
            if not file_path.exists():
                return {"paragraphs": [], "char_estimate": 0}
            st = file_path.stat()
        except (OSError, ValueError):
            return {"paragraphs": [], "char_estimate": 0}

        if st.st_size <= 0:
            return {"paragraphs": [], "char_estimate": 0}

        ext = file_path.suffix.lower()
        paragraphs: list[str] = []
        collected = 0
        char_estimate = max(1, st.st_size // 3)
        head_byte_budget = max(24576, min(65536, max_chars * 8))

        if ext == ".txt":
            try:
                with file_path.open("rb") as f:
                    head = f.read(min(head_byte_budget, st.st_size))
                decoded, enc = _decode_head_bytes(head, is_eof=(len(head) == st.st_size))
                char_estimate = max(1, st.st_size // (2 if enc.startswith(("gb", "utf-16")) else 3))
                for idx, raw_line in enumerate(decoded.splitlines()):
                    cleaned = clean_forum_line(raw_line, enable_filter=self.filter_forum_lines)
                    if not cleaned:
                        continue
                    if idx < 15 and _is_pure_tag_metadata_line(cleaned):
                        continue
                    paragraphs.append(cleaned)
                    collected += len(cleaned)
                    if collected >= max_chars:
                        break
            except OSError:
                pass
        else:
            cached_txt = self.cached_content_path(book_id)
            if cached_txt.exists():
                try:
                    csize = cached_txt.stat().st_size
                    char_estimate = max(1, csize // 3)
                    with cached_txt.open("rb") as f:
                        raw_slice = f.read(min(head_byte_budget, csize))
                    for raw_line in raw_slice.decode("utf-8", errors="ignore").splitlines():
                        cleaned = clean_forum_line(raw_line, enable_filter=self.filter_forum_lines)
                        if not cleaned:
                            continue
                        paragraphs.append(cleaned)
                        collected += len(cleaned)
                        if collected >= max_chars:
                            break
                except OSError:
                    pass
            elif ext == ".docx":
                try:
                    doc = Document(str(file_path))
                    total_doc_chars = 0
                    for para in doc.paragraphs:
                        t = para.text.strip()
                        if not t:
                            continue
                        total_doc_chars += len(t)
                        if collected < max_chars:
                            cleaned = clean_forum_line(t, enable_filter=self.filter_forum_lines)
                            if cleaned:
                                paragraphs.append(cleaned)
                                collected += len(cleaned)
                    char_estimate = max(1, total_doc_chars)
                except Exception:
                    pass
            elif ext == ".doc":
                try:
                    _, ch_paras = self.read_chapter_paragraphs(book_id, rel_path, 0)
                    for p in ch_paras:
                        paragraphs.append(p)
                        collected += len(p)
                        if collected >= max_chars:
                            break
                except Exception:
                    pass

        if paragraphs and collected > max_chars + 80:
            # Trim final paragraph cleanly so preview stays around ~300-600 chars
            excess = collected - max_chars
            last = paragraphs[-1]
            if len(last) > excess + 20:
                paragraphs[-1] = last[: len(last) - excess].rstrip() + "……"

        return {
            "paragraphs": paragraphs,
            "char_estimate": char_estimate,
        }

    def get_or_build_index(self, book_id: int, rel_path: str) -> dict[str, Any]:
        """Return SQLite-persisted chapter index validated against file size + mtime_ns, building on demand."""
        file_path = self.resolve_book_path(rel_path)
        if not file_path.exists():
            raise FileNotFoundError(f"Book file not found: {rel_path}")

        st = file_path.stat()
        cached_txt_path = self.cached_content_path(book_id)

        with self.db.session() as conn:
            row = conn.execute(
                """
                SELECT parser_version, source_size, source_mtime_ns, source_kind,
                       encoding, chapter_count, chapters_json
                FROM chapter_indices
                WHERE book_id = ?
                """,
                (book_id,),
            ).fetchone()

        if row is not None:
            if (
                int(row["parser_version"]) == PARSER_VERSION
                and int(row["source_size"]) == st.st_size
                and int(row["source_mtime_ns"]) == st.st_mtime_ns
                and (row["source_kind"] == "raw_txt" or cached_txt_path.exists())
            ):
                try:
                    chapters = json.loads(row["chapters_json"])
                    return {
                        "parser_version": PARSER_VERSION,
                        "book_id": book_id,
                        "rel_path": rel_path,
                        "source_size": st.st_size,
                        "source_mtime_ns": st.st_mtime_ns,
                        "source_kind": row["source_kind"],
                        "encoding": row["encoding"],
                        "chapter_count": int(row["chapter_count"]),
                        "chapters": chapters,
                    }
                except json.JSONDecodeError:
                    pass

        ext = file_path.suffix.lower()
        if ext == ".txt":
            encoding = detect_txt_encoding(file_path)
            if encoding in {"utf-16-le", "utf-16-be"}:
                _transcode_utf16_to_cache(file_path, encoding, cached_txt_path)
                source_kind = "cached_utf8"
                read_encoding = "utf-8"
                chapters = _stream_index_utf8_or_gb_file(
                    cached_txt_path,
                    encoding="utf-8",
                    filter_forum_lines=self.filter_forum_lines,
                )
            else:
                source_kind = "raw_txt"
                read_encoding = "utf-8" if encoding == "utf-8-sig" else encoding
                chapters = _stream_index_utf8_or_gb_file(
                    file_path,
                    encoding=encoding,
                    filter_forum_lines=self.filter_forum_lines,
                )
        elif ext == ".docx":
            _extract_docx_to_cache(file_path, cached_txt_path)
            source_kind = "cached_utf8"
            read_encoding = "utf-8"
            chapters = _stream_index_utf8_or_gb_file(
                cached_txt_path,
                encoding="utf-8",
                filter_forum_lines=self.filter_forum_lines,
            )
        elif ext == ".doc":
            _extract_doc_to_cache(file_path, cached_txt_path)
            source_kind = "cached_utf8"
            read_encoding = "utf-8"
            chapters = _stream_index_utf8_or_gb_file(
                cached_txt_path,
                encoding="utf-8",
                filter_forum_lines=self.filter_forum_lines,
            )
        else:
            raise ValueError(f"Unsupported file format: {ext}")

        chapter_count = len(chapters)
        now = utc_now_iso()
        chapters_json = json.dumps(chapters, ensure_ascii=False)

        with self.db.session() as conn:
            conn.execute(
                """
                INSERT INTO chapter_indices (
                    book_id, parser_version, source_size, source_mtime_ns,
                    source_kind, encoding, chapter_count, chapters_json, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(book_id) DO UPDATE SET
                    parser_version = excluded.parser_version,
                    source_size = excluded.source_size,
                    source_mtime_ns = excluded.source_mtime_ns,
                    source_kind = excluded.source_kind,
                    encoding = excluded.encoding,
                    chapter_count = excluded.chapter_count,
                    chapters_json = excluded.chapters_json,
                    updated_at = excluded.updated_at
                """,
                (
                    book_id,
                    PARSER_VERSION,
                    st.st_size,
                    st.st_mtime_ns,
                    source_kind,
                    read_encoding,
                    chapter_count,
                    chapters_json,
                    now,
                ),
            )
            conn.execute(
                "UPDATE books SET chapter_count = ? WHERE id = ? AND chapter_count != ?",
                (chapter_count, book_id, chapter_count),
            )

        return {
            "parser_version": PARSER_VERSION,
            "book_id": book_id,
            "rel_path": rel_path,
            "source_size": st.st_size,
            "source_mtime_ns": st.st_mtime_ns,
            "source_kind": source_kind,
            "encoding": read_encoding,
            "chapter_count": chapter_count,
            "chapters": chapters,
        }

    def read_chapter_paragraphs(
        self,
        book_id: int,
        rel_path: str,
        chapter_index: int,
    ) -> tuple[dict[str, Any], list[str]]:
        """Read only the requested chapter byte range without loading the whole book into RAM."""
        index_data = self.get_or_build_index(book_id, rel_path)
        chapters = index_data["chapters"]
        if not chapters:
            return {"index": 0, "title": "正文", "chapter_count": 0}, []

        safe_idx = max(0, min(chapter_index, len(chapters) - 1))
        chapter = chapters[safe_idx]
        start = int(chapter["start"])
        end = int(chapter["end"])

        if index_data["source_kind"] == "cached_utf8":
            target_file = self.cached_content_path(book_id)
        else:
            target_file = self.resolve_book_path(rel_path)

        encoding = index_data.get("encoding", "utf-8")
        with target_file.open("rb") as f:
            f.seek(start)
            raw_slice = f.read(max(0, end - start))

        decoded = raw_slice.decode(encoding, errors="replace")
        paragraphs: list[str] = []
        first_non_empty = True
        chapter_title_stripped = chapter["title"].strip()

        for raw_line in decoded.splitlines():
            cleaned = clean_forum_line(raw_line, enable_filter=self.filter_forum_lines)
            if not cleaned:
                continue
            if first_non_empty:
                first_non_empty = False
                if cleaned == chapter_title_stripped or is_chapter_heading(cleaned):
                    continue
            paragraphs.append(cleaned)

        meta = {
            "index": safe_idx,
            "title": chapter["title"],
            "char_estimate": chapter.get("char_estimate", 0),
            "chapter_count": len(chapters),
        }
        return meta, paragraphs
