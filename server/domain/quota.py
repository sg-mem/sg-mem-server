"""空间配额：写入前检查条目数 / 字节数（0 表示不限）。

规则放在领域层，HTTP / agent 工具 / 以后的导入都复用同一份判断。
"""

from __future__ import annotations

import os
from typing import Any

from server.core.errors import ApiError
from server.repositories import memory_store


def all_space_libraries(space_dir: str) -> list[dict[str, Any]]:
    """空间全量 library（所有成员 self + public），用于配额统计。"""
    result: list[dict[str, Any]] = []
    user_root = os.path.join(space_dir, "user")
    try:
        names = sorted(name for name in os.listdir(user_root)
                       if os.path.isdir(os.path.join(user_root, name)))
    except FileNotFoundError:
        names = []
    for user_id in names:
        result.append({"prefix": f"user/{user_id}",
                       "base": os.path.join(user_root, user_id),
                       "layer": memory_store.LAYER_SELF, "author": user_id})
    result.append({"prefix": "public", "base": memory_store.public_dir(space_dir),
                   "layer": memory_store.LAYER_SPACE, "author": None})
    return result


def setting_of(settings: dict[str, Any] | None) -> dict[str, Any]:
    quota = (settings or {}).get("quota")
    return quota if isinstance(quota, dict) else {}


def enforce_write_quota(space_dir: str, settings: dict[str, Any] | None,
                        libraries: list[dict[str, Any]],
                        *, incoming_bytes: int = 0) -> None:
    """超过配额时抛 409 ``quota_exceeded``；未配置（0）时直接放行。"""
    quota = setting_of(settings)
    try:
        max_entries = int(quota.get("maxEntries") or 0)
    except (TypeError, ValueError):
        max_entries = 0
    try:
        max_bytes = int(quota.get("maxBytes") or 0)
    except (TypeError, ValueError):
        max_bytes = 0
    if max_entries <= 0 and max_bytes <= 0:
        return
    stats = memory_store.space_stats(space_dir, all_space_libraries(space_dir))
    if max_entries > 0 and int(stats.get("entries") or 0) >= max_entries:
        raise ApiError("quota_exceeded",
                       f"空间记忆条数已达上限（{max_entries} 条），请删除旧记忆或调大配额")
    if max_bytes > 0 and int(stats.get("bytes") or 0) + max(0, incoming_bytes) > max_bytes:
        raise ApiError("quota_exceeded",
                       f"空间记忆容量将超过上限（{max_bytes} 字节），请删除旧记忆或调大配额")
