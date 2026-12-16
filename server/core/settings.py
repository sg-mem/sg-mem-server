"""配置分层：系统配置（service.json）与空间设置（runtime.db）的合并与校验。

空间设置只允许行为参数；模型、凭据、存储、回收站、监听地址一律拒绝。
"""

from __future__ import annotations

import copy
from typing import Any

from server.core import cron
from server.core.i18n import normalize_locale
from server.core.errors import invalid_argument


SPACE_SETTINGS_DEFAULTS: dict[str, Any] = {
    "version": 1,
    "language": "auto",
    "retrieval": {"mode": "hybrid", "topK": 8, "minScore": 0.15,
                  "keywordWeight": 0.6, "vectorWeight": 0.4, "rerank": False},
    "capture": {"enabled": True},
    "distill": {"enabled": True, "auto": False, "schedule": "", "autoPublishHours": 0,
                "model": ""},
    "skills": {"enabled": True, "auto": True, "schedule": "",
               "minIntervalHours": 6, "selfEnabled": True,
               "selfMinIntervalHours": 24, "selfMaxUsersPerRun": 5,
               "minEvidence": 2, "minDistinctSessions": 2, "minConfidence": 0.6,
               "maxDraftsPerRun": 10, "maxEvidencePerRun": 30, "model": ""},
    "memory": {"redactSecrets": True, "maxEntryBytes": 1048576},
    "quota": {"maxEntries": 0, "maxBytes": 0},
    "backup": {"enabled": True, "keep": 7},
    "providers": {"embedding": {"active": ""}, "llm": {"active": ""}, "agent": {"active": ""}},
}

# 只属于系统配置的顶层键（出现即 400）。
FORBIDDEN_TOP = {"llm", "embedding", "apikey", "apikeyenv", "host", "port",
                 "datadir", "data_dir", "trash", "auth", "spaces", "limits",
                 "storage", "configpath", "config_path", "requestlog", "request_log"}

ALLOWED_TOP = {"version", "language", "retrieval", "capture", "distill", "skills", "memory",
               "quota", "backup", "providers"}

_NUMERIC_RANGES: dict[tuple[str, str], tuple[float, float]] = {
    ("retrieval", "topK"): (1, 50),
    ("retrieval", "minScore"): (0, 1),
    ("retrieval", "keywordWeight"): (0, 1),
    ("retrieval", "vectorWeight"): (0, 1),
    ("memory", "maxEntryBytes"): (1024, 16 * 1024 * 1024),
    ("quota", "maxEntries"): (0, 10_000_000),
    ("quota", "maxBytes"): (0, 1_000_000_000_000),
    ("backup", "keep"): (0, 365),
    ("distill", "autoPublishHours"): (0, 720),
    ("skills", "minIntervalHours"): (1, 720),
    ("skills", "selfMinIntervalHours"): (1, 720),
    ("skills", "selfMaxUsersPerRun"): (1, 50),
    ("skills", "minEvidence"): (1, 20),
    ("skills", "minDistinctSessions"): (1, 20),
    ("skills", "minConfidence"): (0, 1),
    ("skills", "maxDraftsPerRun"): (1, 50),
    ("skills", "maxEvidencePerRun"): (1, 100),
}


def deep_merge(base: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    result = copy.deepcopy(base)
    for key, value in (patch or {}).items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = deep_merge(result[key], value)
        else:
            result[key] = copy.deepcopy(value)
    return result


def _check_forbidden(raw: dict[str, Any], path: str = "") -> None:
    if not isinstance(raw, dict):
        return
    for key, value in raw.items():
        lowered = str(key).lower()
        # providers 组里的 embedding/llm/agent 只是「选哪个服务商」，不是系统配置。
        if path == "providers." and lowered in {"embedding", "llm", "agent"}:
            continue
        if lowered in FORBIDDEN_TOP:
            raise invalid_argument(f"空间设置不能包含系统字段：{path + key}")
        if isinstance(value, dict):
            _check_forbidden(value, f"{path}{key}.")


def validate_space_settings(raw: dict[str, Any]) -> dict[str, Any]:
    """白名单 + 类型 + 范围校验；未知键直接拒绝（封闭开发，不静默丢弃）。"""
    if not isinstance(raw, dict):
        raise invalid_argument("空间设置必须是 JSON 对象")
    _check_forbidden(raw)
    unknown_top = {key for key in raw if key not in ALLOWED_TOP}
    if unknown_top:
        raise invalid_argument(f"空间设置里有未知字段：{', '.join(sorted(unknown_top))}")
    result: dict[str, Any] = {}
    for group in ALLOWED_TOP:
        if group not in raw:
            continue
        value = raw[group]
        if group == "version":
            if not isinstance(value, int) or value < 1:
                raise invalid_argument("version 必须是正整数")
            result[group] = value
            continue
        if group == "language":
            if not isinstance(value, str) or (value.lower() != "auto" and normalize_locale(value) != value):
                raise invalid_argument("language 只能是 auto 或受支持的语言代码")
            result[group] = "auto" if value.lower() == "auto" else value
            continue
        if not isinstance(value, dict):
            raise invalid_argument(f"{group} 必须是 JSON 对象")
        defaults = SPACE_SETTINGS_DEFAULTS[group]
        unknown = {key for key in value if key not in defaults}
        if unknown:
            raise invalid_argument(f"{group} 里有未知字段：{', '.join(sorted(unknown))}")
        clean: dict[str, Any] = {}
        for key, item in value.items():
            default = defaults[key]
            if isinstance(default, bool):
                if not isinstance(item, bool):
                    raise invalid_argument(f"{group}.{key} 必须是布尔值")
            elif isinstance(default, (int, float)):
                if isinstance(item, bool) or not isinstance(item, (int, float)):
                    raise invalid_argument(f"{group}.{key} 必须是数字")
                low, high = _NUMERIC_RANGES.get((group, key), (0, 10**9))
                if float(item) < low or float(item) > high:
                    raise invalid_argument(f"{group}.{key} 必须在 {low}–{high} 之间")
                clean[key] = float(item) if isinstance(default, float) else int(item)
                continue
            elif isinstance(default, str):
                if not isinstance(item, str):
                    raise invalid_argument(f"{group}.{key} 必须是字符串")
                if group in {"distill", "skills"} and key == "schedule":
                    problem = cron.validate(item)
                    if problem:
                        raise invalid_argument(problem)
            clean[key] = item
        result[group] = clean
    return result


def resolve_space_settings(space: dict[str, Any], system_config: dict[str, Any] | None = None) -> dict[str, Any]:
    """系统默认 → 空间覆盖；返回完整设置（不改库）。"""
    system_config = system_config or {}
    defaults_cfg = system_config.get("defaults") if isinstance(system_config.get("defaults"), dict) else {}
    base = deep_merge(SPACE_SETTINGS_DEFAULTS, {
        "retrieval": defaults_cfg.get("retrieval") or {},
        "capture": defaults_cfg.get("capture") or {},
        "distill": defaults_cfg.get("distill") or {},
        "skills": defaults_cfg.get("skills") or {},
    })
    stored = space.get("settings") if isinstance(space.get("settings"), dict) else {}
    merged = deep_merge(base, stored)
    merged.setdefault("version", 1)
    return merged


def merge_space_settings(current: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(patch, dict):
        raise invalid_argument("设置必须是 JSON 对象")
    # 合并前只校验 patch 的字段（允许部分更新），再对合并结果做整体校验。
    validate_space_settings(patch)
    merged = deep_merge(current or {}, patch)
    validate_space_settings(merged)
    return merged


def space_language(space: dict[str, Any] | None) -> str:
    """读取空间内容语言设置；未设置返回 auto。"""
    if not isinstance(space, dict):
        return "auto"
    settings = space.get("settings") if isinstance(space.get("settings"), dict) else {}
    value = str(settings.get("language") or "auto").strip()
    return value or "auto"
