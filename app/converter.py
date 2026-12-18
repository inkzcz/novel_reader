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


def to_simplified(text: str, mode: str = "tw2sp") -> str:
    """Convert Traditional Chinese text to Simplified Chinese purely offline.

    Modes:
    - 'tw2sp': Traditional to Simplified including common regional vocabulary mapping (default).
    - 't2s': Character-level Traditional to Simplified conversion.
    - 'hk2s': Hong Kong Traditional variant to Simplified conversion.
    """
    if not text:
        return ""
    return _get_converter(mode).convert(text)


def normalize_search_text(text: str) -> str:
    """Normalize text into simplified case-folded form for case-insensitive & Simp/Trad matching."""
    if not text:
        return ""
    simplified = to_simplified(text, mode="tw2sp").casefold()
    return _WHITESPACE_RE.sub(" ", simplified).strip()
