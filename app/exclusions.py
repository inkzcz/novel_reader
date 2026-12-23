"""Exclusion pattern normalization, file matching, and os.walk directory-level pruning."""

from __future__ import annotations

from dataclasses import dataclass
from fnmatch import fnmatchcase
from pathlib import PurePosixPath
from typing import Any


VALID_RULE_TYPES = {"auto", "folder", "file", "glob"}
_GLOB_CHARS = {"*", "?", "["}


def has_glob_magic(pattern: str) -> bool:
    return any(ch in pattern for ch in _GLOB_CHARS)


def normalize_exclude_pattern(raw_pattern: str, rule_type: str = "auto") -> tuple[str, str]:
    """Validate and normalize a relative exclusion pattern into canonical POSIX form.

    Returns (normalized_pattern, resolved_rule_type).
    """
    if rule_type not in VALID_RULE_TYPES:
        raise ValueError(f"无效的排除规则类型：{rule_type}")

    cleaned = raw_pattern.strip().replace("\\", "/")
    while cleaned.startswith("./"):
        cleaned = cleaned[2:]
    cleaned = cleaned.lstrip("/")

    # Collapse duplicate slashes
    while "//" in cleaned:
        cleaned = cleaned.replace("//", "/")

    if not cleaned or cleaned in {".", "..", "/"}:
        raise ValueError("排除规则不能为空，且不能直接排除整个书库根目录。")

    parts = [p for p in cleaned.split("/") if p]
    if not parts or any(p == ".." for p in parts):
        raise ValueError("排除规则不能包含上级目录跳转（..）。")

    if cleaned in {"*", "**"}:
        raise ValueError("为防止误排全部书目，不支持单独使用全库通配符 '*'。")

    has_trailing_slash = cleaned.endswith("/")
    core = "/".join(parts)

    if rule_type == "folder" or (rule_type == "auto" and has_trailing_slash):
        resolved_type = "folder"
        normalized = f"{core}/"
    elif rule_type == "glob" or (rule_type == "auto" and has_glob_magic(core)):
        resolved_type = "glob"
        normalized = f"{core}/" if has_trailing_slash else core
    elif rule_type == "file":
        resolved_type = "file"
        normalized = core
    else:
        # 'auto' without trailing slash or wildcards: matches exact file OR directory prefix
        resolved_type = "auto"
        normalized = core

    if len(normalized) > 200:
        raise ValueError("排除规则长度不能超过 200 个字符。")

    return normalized, resolved_type


@dataclass(frozen=True)
class CompiledExcludeRule:
    id: int
    pattern: str
    pattern_cf: str
    core_cf: str
    rule_type: str
    has_slash_in_core: bool
    is_glob: bool


class ExclusionMatcher:
    """Fast case-insensitive matcher supporting directory-level pruning during os.walk."""

    def __init__(self, rules: list[dict[str, Any]] | None = None) -> None:
        compiled: list[CompiledExcludeRule] = []
        for r in rules or []:
            if not r.get("enabled", True):
                continue
            raw_pat = str(r.get("pattern", "")).strip()
            if not raw_pat:
                continue
            rtype = str(r.get("rule_type", "auto"))
            core = raw_pat.rstrip("/")
            core_cf = core.casefold()
            compiled.append(
                CompiledExcludeRule(
                    id=int(r.get("id", 0)),
                    pattern=raw_pat,
                    pattern_cf=raw_pat.casefold(),
                    core_cf=core_cf,
                    rule_type=rtype,
                    has_slash_in_core=("/" in core_cf),
                    is_glob=has_glob_magic(core_cf),
                )
            )
        self.rules = compiled

    @property
    def has_active_rules(self) -> bool:
        return len(self.rules) > 0

    def is_dir_excluded(self, rel_dir: str) -> bool:
        """Return True if an entire relative directory should be pruned during os.walk."""
        if not self.rules:
            return False
        norm_dir = rel_dir.strip("/").replace("\\", "/")
        if not norm_dir or norm_dir == ".":
            return False

        dir_cf = norm_dir.casefold()
        dir_name_cf = PurePosixPath(dir_cf).name

        for rule in self.rules:
            if rule.rule_type == "file":
                continue

            if rule.rule_type == "folder":
                if rule.is_glob:
                    if rule.has_slash_in_core:
                        if fnmatchcase(dir_cf, rule.core_cf):
                            return True
                    else:
                        if fnmatchcase(dir_name_cf, rule.core_cf) or fnmatchcase(dir_cf, rule.core_cf):
                            return True
                else:
                    if dir_cf == rule.core_cf or dir_cf.startswith(f"{rule.core_cf}/"):
                        return True
                    # Single-segment dot-folder rule like '.metadata/' prunes at any depth
                    if not rule.has_slash_in_core and rule.core_cf.startswith(".") and dir_name_cf == rule.core_cf:
                        return True

            elif rule.rule_type == "glob":
                if rule.pattern_cf.endswith("/"):
                    target_glob = rule.core_cf
                    if rule.has_slash_in_core:
                        if fnmatchcase(dir_cf, target_glob):
                            return True
                    elif fnmatchcase(dir_name_cf, target_glob):
                        return True
                elif rule.core_cf.endswith("/*"):
                    parent_pat = rule.core_cf[:-2]
                    if parent_pat and not has_glob_magic(parent_pat):
                        if dir_cf == parent_pat or dir_cf.startswith(f"{parent_pat}/"):
                            return True
                elif not rule.has_slash_in_core:
                    # Basename glob like 'temp_*' without extension also prunes matching folder names if no dot in glob
                    if "." not in rule.core_cf and fnmatchcase(dir_name_cf, rule.core_cf):
                        return True

            else:  # 'auto' without trailing slash or glob (e.g. 'backups' or 'archive/old')
                if dir_cf == rule.core_cf or dir_cf.startswith(f"{rule.core_cf}/"):
                    return True

        return False

    def is_file_excluded(self, rel_path: str) -> bool:
        """Return True if a relative file path matches any active folder, file, prefix, or wildcard rule."""
        norm_path = rel_path.strip("/").replace("\\", "/")
        if not norm_path:
            return False

        p = PurePosixPath(norm_path)
        # Built-in skip for dotfiles and Office temporary lock files
        if any(part.startswith(".") for part in p.parts) or p.name.startswith("~$"):
            return True

        if not self.rules:
            return False

        path_cf = norm_path.casefold()
        name_cf = p.name.casefold()

        # Check parent directories first so directory rules match already-indexed DB paths consistently
        parent_parts = p.parts[:-1]
        if parent_parts:
            acc = ""
            for seg in parent_parts:
                acc = f"{acc}/{seg}" if acc else seg
                if self.is_dir_excluded(acc):
                    return True

        for rule in self.rules:
            if rule.rule_type == "folder":
                if not rule.is_glob and (path_cf == rule.core_cf or path_cf.startswith(f"{rule.core_cf}/")):
                    return True
                if rule.is_glob and fnmatchcase(path_cf, f"{rule.core_cf}/*"):
                    return True

            elif rule.rule_type == "file":
                if path_cf == rule.core_cf:
                    return True

            elif rule.rule_type == "glob":
                if rule.has_slash_in_core:
                    if fnmatchcase(path_cf, rule.core_cf):
                        return True
                else:
                    if fnmatchcase(name_cf, rule.core_cf) or fnmatchcase(path_cf, rule.core_cf):
                        return True

            else:  # 'auto'
                if path_cf == rule.core_cf or path_cf.startswith(f"{rule.core_cf}/"):
                    return True

        return False
