"""Multi-signal tag similarity recommendation engine for fast tag merge candidate discovery."""

from __future__ import annotations

import re
from difflib import SequenceMatcher
from typing import Any

from app.db import canonical_tag_key, parse_tag_category


# Generic literary suffix/prefix modifiers stripped ONLY to extract core root stem (>= 2 chars)
_GENERIC_SUFFIX_RE = re.compile(
    r"(?:小说|故事|文学|作品|题材|元素|系列|合集|类型|风格|流派|主义|设定|世界|向|文|类|流|系|风|篇|版|本|集)$"
)
_GENERIC_PREFIX_RE = re.compile(r"^(?:已|未|超|微|轻|硬|软|纯|泛|大|小|新|旧)")
_PUNCT_STRIP_RE = re.compile(r"[\s\-_—·./\\|()（）\[\]【】]+")

# Neutral mainstream literary genre/status synonym clusters
_SYNONYM_GROUPS: list[set[str]] = [
    {"科幻", "科学幻想", "scifi", "sci-fi", "sf"},
    {"完结", "完本", "全本", "全集", "已完结", "已完本", "完结版", "completed", "finished", "end"},
    {"连载", "连载中", "未完", "未完结", "更新中", "ongoing"},
    {"推理", "悬疑", "侦探", "刑侦", "破案", "解谜", "悬疑推理", "mystery", "detective"},
    {"奇幻", "魔幻", "西幻", "西方奇幻", "魔法", "剑与魔法", "fantasy"},
    {"仙侠", "修真", "修仙", "古典仙侠", "现代修真", "凡人流"},
    {"武侠", "江湖", "传统武侠", "新武侠", "国术"},
    {"历史", "架空历史", "历史架空", "历史军事", "古代", "古风"},
    {"星际", "太空", "宇宙", "星战", "太空歌剧", "星舰", "机甲"},
    {"末世", "末日", "废土", "灾变", "末世危机", "求生"},
    {"日常", "轻松", "温馨", "治愈", "慢热", "种田", "田园"},
    {"网游", "游戏", "电竞", "虚拟网游", "全息网游", "游戏异界"},
    {"短篇", "短篇集", "微小说", "短故事"},
    {"中篇", "中短篇"},
    {"长篇", "大长篇", "超长篇"},
    {"穿越", "时空穿越", "穿越时空", "快穿", "穿书"},
    {"重生", "回到过去", "年代", "年代文"},
    {"都市", "现代", "现实", "职场", "商战"},
    {"无限", "无限流", "诸天", "副本", "轮回"},
    {"科普", "硬核科普", "纪实", "非虚构"},
]

_TERM_TO_CLUSTERS: dict[str, set[int]] = {}
for _idx, _grp in enumerate(_SYNONYM_GROUPS):
    for _term in _grp:
        _norm_term = canonical_tag_key(_term)
        _compact_term = _PUNCT_STRIP_RE.sub("", _norm_term)
        _TERM_TO_CLUSTERS.setdefault(_norm_term, set()).add(_idx)
        if _compact_term:
            _TERM_TO_CLUSTERS.setdefault(_compact_term, set()).add(_idx)


def _extract_tag_features(tag: dict[str, Any]) -> dict[str, Any]:
    raw_name = str(tag.get("name") or "")
    parsed_name, _ = parse_tag_category(raw_name)
    full_norm = str(tag.get("name_norm") or "") or canonical_tag_key(parsed_name)

    if ":" in full_norm:
        cat_norm, body_norm = full_norm.split(":", 1)
        cat_norm = cat_norm.strip()
        body_norm = body_norm.strip()
    else:
        cat_norm = ""
        body_norm = full_norm.strip()

    compact = _PUNCT_STRIP_RE.sub("", body_norm)

    core = compact
    stripped_suf = _GENERIC_SUFFIX_RE.sub("", core)
    if len(stripped_suf) >= 2 or (len(stripped_suf) == 1 and "\u4e00" <= stripped_suf <= "\u9fff"):
        core = stripped_suf

    stripped_pre = _GENERIC_PREFIX_RE.sub("", core)
    if len(stripped_pre) >= 2:
        core = stripped_pre

    clusters: set[int] = set()
    for probe in (body_norm, compact, core):
        if probe in _TERM_TO_CLUSTERS:
            clusters.update(_TERM_TO_CLUSTERS[probe])

    bigrams = {core[i : i + 2] for i in range(len(core) - 1)} if len(core) >= 2 else set()
    chars = set(core)
    is_ascii = compact.isascii()

    return {
        "full_norm": full_norm,
        "cat_norm": cat_norm,
        "body_norm": body_norm,
        "compact": compact,
        "core": core,
        "clusters": clusters,
        "chars": chars,
        "bigrams": bigrams,
        "is_ascii": is_ascii,
    }


def score_tag_similarity(
    feat_a: dict[str, Any],
    feat_b: dict[str, Any],
    *,
    count_a: int = 0,
    count_b: int = 0,
    shared_books: int = 0,
) -> tuple[float, str]:
    """Compute similarity score in [0, 1] and human-readable reason between target A and candidate B."""
    body_a = feat_a["compact"]
    body_b = feat_b["compact"]
    core_a = feat_a["core"]
    core_b = feat_b["core"]
    if not body_a or not body_b:
        return 0.0, ""

    best_score = 0.0
    best_reason = ""

    # 1. Exact body match after stripping category prefix / punctuation (e.g. '题材:科幻' vs '科幻', 'Sci-Fi' vs 'SciFi')
    if body_a == body_b:
        best_score = 0.97
        best_reason = "去前缀/符号同名"

    # 2. Exact stripped core root match (e.g. '科幻' vs '硬科幻' / '科幻小说' / '科幻文')
    if best_score < 0.92 and core_a == core_b and (len(core_a) >= 2 or not feat_a["is_ascii"]):
        best_score = 0.92
        best_reason = "同核心词根"

    # 3. Curated literary synonym / near-synonym cluster match (e.g. '科幻' <-> 'SciFi', '完结' <-> '完本')
    if best_score < 0.88 and feat_a["clusters"] and (feat_a["clusters"] & feat_b["clusters"]):
        best_score = 0.88
        best_reason = "同义/近义归类"

    # 4. Inverted character / token order (e.g. '都市异能' <-> '异能都市', '历史架空' <-> '架空历史')
    if (
        best_score < 0.86
        and len(core_a) >= 2
        and len(core_a) == len(core_b)
        and core_a != core_b
        and sorted(core_a) == sorted(core_b)
    ):
        best_score = 0.86
        best_reason = "词序互换"

    # 5. Substring / root containment (e.g. '推理' <-> '悬疑推理' / '本格推理')
    if best_score < 0.85:
        for probe_short, probe_long in ((core_a, body_b), (core_b, body_a), (body_a, body_b), (body_b, body_a)):
            if len(probe_short) > len(probe_long):
                continue
            min_req = 3 if probe_short.isascii() else (1 if len(probe_long) <= 3 else 2)
            if len(probe_short) >= min_req and probe_short in probe_long:
                ratio = len(probe_short) / max(1, len(probe_long))
                cand_score = 0.64 + 0.24 * ratio
                if cand_score > best_score:
                    best_score = cand_score
                    best_reason = "包含核心词"

    # 6. Edit / N-gram lexical similarity on stripped cores (catches 1-char typos & compound overlap)
    if best_score < 0.78:
        if feat_a["is_ascii"] and feat_b["is_ascii"]:
            if len(core_a) >= 3 and len(core_b) >= 3:
                seq_ratio = SequenceMatcher(None, core_a, core_b).ratio()
                if seq_ratio >= 0.74 and seq_ratio * 0.88 > best_score:
                    best_score = seq_ratio * 0.88
                    best_reason = "拼写相近"
        else:
            shared_chars = feat_a["chars"] & feat_b["chars"]
            if len(shared_chars) >= 2 and (len(core_a) + len(core_b)) > 0:
                uni_dice = (2.0 * len(shared_chars)) / (len(feat_a["chars"]) + len(feat_b["chars"]))
                bi_union = len(feat_a["bigrams"]) + len(feat_b["bigrams"])
                bi_dice = (
                    (2.0 * len(feat_a["bigrams"] & feat_b["bigrams"])) / bi_union
                    if bi_union > 0
                    else uni_dice
                )
                lex_score = 0.52 * uni_dice + 0.48 * bi_dice
                if feat_a["cat_norm"] and feat_a["cat_norm"] == feat_b["cat_norm"]:
                    lex_score += 0.05
                if lex_score >= 0.50 and lex_score > best_score:
                    best_score = min(0.84, lex_score)
                    best_reason = "字词高度重合"

    # 7. Book co-occurrence signal boost / discovery
    if shared_books >= 2:
        denom = max(1, min(max(1, count_a), max(1, count_b)))
        co_ratio = min(1.0, shared_books / denom)
        if best_score >= 0.35:
            best_score = min(0.99, best_score + 0.08 * co_ratio)
        elif shared_books >= 3 and co_ratio >= 0.75:
            best_score = 0.52 + 0.20 * co_ratio
            best_reason = f"同书高频共现({shared_books}册)"

    return round(best_score, 3), best_reason


def rank_similar_tags(
    target_tag: dict[str, Any],
    all_tags: list[dict[str, Any]],
    *,
    cooccurrence_counts: dict[int, int] | None = None,
    limit: int = 24,
    min_score: float = 0.45,
) -> list[dict[str, Any]]:
    """Return top-N tags similar to target_tag ordered by similarity score and active book_count."""
    target_id = int(target_tag["id"])
    target_feat = _extract_tag_features(target_tag)
    target_book_count = int(target_tag.get("book_count") or 0)
    co_map = cooccurrence_counts or {}

    scored: list[dict[str, Any]] = []
    for cand in all_tags:
        cid = int(cand["id"])
        if cid == target_id:
            continue
        cand_feat = _extract_tag_features(cand)
        cand_book_count = int(cand.get("book_count") or 0)
        shared = int(co_map.get(cid, 0))

        score, reason = score_tag_similarity(
            target_feat,
            cand_feat,
            count_a=target_book_count,
            count_b=cand_book_count,
            shared_books=shared,
        )
        if score >= min_score:
            scored.append(
                {
                    **cand,
                    "similarity_score": score,
                    "similarity_reason": reason,
                    "shared_books": shared,
                }
            )

    scored.sort(
        key=lambda x: (
            -x["similarity_score"],
            -int(x.get("book_count") or 0),
            x.get("name_norm") or "",
        )
    )
    return scored[: max(1, min(100, int(limit)))]
