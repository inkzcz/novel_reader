"""Offline Traditional-to-Simplified Chinese conversion and case-folded search/tag normalization."""

from __future__ import annotations

import re
from functools import lru_cache
from opencc import OpenCC


SUPPORTED_MODES = {"tw2sp", "t2s", "hk2s"}
_WHITESPACE_RE = re.compile(r"\s+")


@lru_cache(maxsize=4)
def _get_converter(mode: str) -> OpenCC:
    safe_mode = mode if mode in SUPPORTED_MODES else "tw2sp"
    return OpenCC(safe_mode)


@lru_cache(maxsize=16384)
def _convert_short_cached(text: str, mode: str) -> str:
    return _get_converter(mode).convert(text)


@lru_cache(maxsize=16384)
def _normalize_short_cached(text: str) -> str:
    simplified = _convert_short_cached(text, "tw2sp").casefold()
    return _WHITESPACE_RE.sub(" ", simplified).strip()


def to_simplified(text: str, mode: str = "tw2sp") -> str:
    """Convert Traditional Chinese text to Simplified Chinese purely offline.

    Short strings (<= 96 chars: tag names, authors, titles, chapter headings) use a bounded
    LRU cache so rendering thousands of tags takes < 1ms without caching chapter body text.
    """
    if not text:
        return ""
    if len(text) <= 96:
        return _convert_short_cached(text, mode)
    return _get_converter(mode).convert(text)


def normalize_search_text(text: str) -> str:
    """Normalize text into simplified case-folded form for case-insensitive & Simp/Trad matching."""
    if not text:
        return ""
    if len(text) <= 96:
        return _normalize_short_cached(text)
    simplified = to_simplified(text, mode="tw2sp").casefold()
    return _WHITESPACE_RE.sub(" ", simplified).strip()
