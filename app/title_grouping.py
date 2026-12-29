"""Base-title normalization and variant grouping (e.g. 'A' <-> 'A_后缀' / 'A(精校版)') for automatic tag sync."""

from __future__ import annotations

import re
from functools import lru_cache
from typing import Any

from app.converter import normalize_search_text


_OUTER_QUOTES_CHARS = " \t\u3000《》〈〉「」『』\"'“”‘’"

# Leading tag-like bracketed prefixes such as "[精校] 远航纪事", "【完结】远航纪事"
_LEADING_EDITION_BRACKET_RE = re.compile(
    r"^(?:\[[^\]]{1,16}\]|【[^】]{1,16}】|\([^)]{1,16}\)|（[^）]{1,16}）)\s*"
)

# Trailing bracketed suffixes such as "远航纪事(精校版)", "远航纪事（修订版）", "远航纪事 [1-500]", "远航纪事 (1)"
_TRAILING_BRACKET_RE = re.compile(
    r"[\s\-_—·.]*(?:\([^()]{1,28}\)|（[^（）]{1,28}）|\[[^\[\]]{1,28}\]|【[^【】]{1,28}】)\s*$"
)

# Delimited edition / version / chapter / date / copy suffixes: e.g. "A_精校版", "A-1-500章", "A_v2.1", "A 完结全本", "A_20261229"
_DELIMITED_EDITION_SUFFIX_RE = re.compile(
    r"[\s\-_—·.:：]+(?:"
    r"精校(?:版|全本|完结)?|校对(?:版)?|二校|三校|修订(?:版|归档版)?|完结(?:版|全本|\+番外|番外)?|"
    r"完本|全本|全集|完整(?:版)?|未删减(?:版)?|无删减(?:版)?|珍藏(?:版)?|典藏(?:版)?|整理(?:版)?|"
    r"归档(?:版)?|合集|番外(?:篇|合集|全)?|更新(?:版|至.*)?|连载(?:中|至.*)?|正式(?:版)?|"
    r"最终(?:版)?|最新(?:版)?|重制(?:版)?|重置(?:版)?|备份|副本|copy(?:\s*\d+)?|"
    r"v\d+(?:\.\d+)*|ver\.?\s*\d+(?:\.\d+)*|"
    r"第?\s*\d+\s*[-~～至到]\s*\d+\s*[章回节卷部篇]?|"
    r"至第?\s*\d+\s*[章回节卷部篇]|"
    r"第?\s*\d+\s*[章回节卷部篇](?:完|全)?|"
    r"\d{6,8}|\(\d+\)|（\d+）"
    r")\s*$",
    re.IGNORECASE,
)

# Directly attached well-known edition suffixes without delimiter (requires >= 2 chars remaining stem)
_ATTACHED_EDITION_SUFFIX_RE = re.compile(
    r"(?:精校版|精校全本|校对版|修订版|完结版|完结全本|未删减版|无删减版|完整版|珍藏版|典藏版|整理版|重制版)\s*$"
)

_TRIM_SEPARATORS = " \t\u3000-_—·.:："
_PREFIX_DELIMITERS = ("_", "-", "—", " ", "·", ":")


@lru_cache(maxsize=16384)
def extract_base_title_key(raw_title: str) -> str:
    """Normalize a book title into its canonical base-title stem (Simp/Trad + case + edition stripped)."""
    norm = normalize_search_text(raw_title or "").strip(_OUTER_QUOTES_CHARS)
    if not norm:
        return ""

    # Strip leading edition badge like "[精校] 远航纪事" if remaining title has >= 2 chars
    m_lead = _LEADING_EDITION_BRACKET_RE.match(norm)
    if m_lead:
        rem = norm[m_lead.end() :].strip(_OUTER_QUOTES_CHARS).strip(_TRIM_SEPARATORS)
        if len(rem) >= 2:
            norm = rem

    # Iteratively strip trailing bracketed notes and known edition/version/chapter suffixes
    for _ in range(5):
        changed = False

        m_br = _TRAILING_BRACKET_RE.search(norm)
        if m_br:
            candidate = norm[: m_br.start()].strip(_OUTER_QUOTES_CHARS).strip(_TRIM_SEPARATORS)
            if len(candidate) >= 1:
                norm = candidate
                changed = True

        m_ed = _DELIMITED_EDITION_SUFFIX_RE.search(norm)
        if m_ed:
            candidate = norm[: m_ed.start()].strip(_OUTER_QUOTES_CHARS).strip(_TRIM_SEPARATORS)
            if len(candidate) >= 1:
                norm = candidate
                changed = True

        m_att = _ATTACHED_EDITION_SUFFIX_RE.search(norm)
        if m_att:
            candidate = norm[: m_att.start()].strip(_OUTER_QUOTES_CHARS).strip(_TRIM_SEPARATORS)
            if len(candidate) >= 2:
                norm = candidate
                changed = True

        if not changed:
            break

    return norm.strip(_OUTER_QUOTES_CHARS).strip(_TRIM_SEPARATORS)


def _iter_delimiter_prefixes(key: str) -> list[str]:
    """Yield candidate base prefixes before '_', '-', ' ', etc. (longest first) for 'A' <-> 'A_后缀' matching."""
    candidates: list[str] = []
    seen: set[str] = set()

    for delim in _PREFIX_DELIMITERS:
        if delim not in key:
            continue
        min_len = 1 if delim == "_" else 2
        pos = key.rfind(delim)
        while pos > 0:
            prefix = key[:pos].strip(_TRIM_SEPARATORS)
            if len(prefix) >= min_len and prefix not in seen:
                seen.add(prefix)
                candidates.append(prefix)
            pos = key.rfind(delim, 0, pos)

    candidates.sort(key=len, reverse=True)
    return candidates


def resolve_title_groups(
    books: list[dict[str, Any]],
    known_author_norms: set[str] | None = None,
) -> dict[str, list[dict[str, Any]]]:
    """Group books that share the same base title or match 'A' <-> 'A_后缀' delimiter-prefix variants.

    Safety guarantees:
    - Exact base keys after stripping brackets/editions group automatically (e.g. 'A(精校版)' & 'A[完结]').
    - Arbitrary suffix variants ('A_后缀', 'A-后缀') group into 'A' whenever 'A' exists as a book's base key
      and 'A' is not merely an author name prefix (preventing '作者_书1' & '作者_书2' false positives).
    """
    author_set = {a for a in (known_author_norms or set()) if a}

    initial_keys: dict[int, str] = {}
    pure_title_keys: set[str] = set()

    for b in books:
        bid = int(b["id"])
        b_key = extract_base_title_key(str(b.get("title") or ""))
        initial_keys[bid] = b_key
        if not b_key:
            continue
        # A key counts as an anchor book title if it is not purely an author name,
        # OR if the book has a different author / no underscore delimiter
        raw_title = str(b.get("title") or "")
        b_author_norm = str(b.get("author_norm") or "").strip()
        if b_key not in author_set or (b_author_norm and b_author_norm != b_key) or ("_" not in raw_title and "-" not in raw_title):
            pure_title_keys.add(b_key)

    groups: dict[str, list[dict[str, Any]]] = {}
    for b in books:
        bid = int(b["id"])
        b_key = initial_keys.get(bid, "")
        if not b_key:
            continue

        resolved_key = b_key
        for cand_prefix in _iter_delimiter_prefixes(b_key):
            if cand_prefix in pure_title_keys and cand_prefix not in author_set:
                resolved_key = cand_prefix
                break
            # Even if cand_prefix happens to equal some author name, allow if an explicit book has exact title == cand_prefix
            if cand_prefix in pure_title_keys and b_key.startswith(f"{cand_prefix}_"):
                resolved_key = cand_prefix
                break

        groups.setdefault(resolved_key, []).append(b)

    return groups
