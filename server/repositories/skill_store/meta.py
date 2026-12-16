"""``meta.json`` 读写：进程内锁、原子写、版本索引小工具。"""

from __future__ import annotations

import datetime
import json
import threading
from typing import Any

from server.repositories.memory_store.files import _atomic_write


OPEN_STATUSES = ("draft", "in_review")


# 单进程部署假设：同一进程内所有技能写操作串行；空间级结晶锁在 service 层另加。
_LOCK = threading.RLock()


def lock() -> threading.RLock:
    return _LOCK


def now_iso() -> str:
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def read_meta(path: str) -> dict[str, Any] | None:
    try:
        with open(path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


def write_meta(path: str, meta: dict[str, Any]) -> None:
    text = json.dumps(meta, ensure_ascii=False, indent=2) + "\n"
    _atomic_write(path, text)


def new_meta(*, layer: str, owner_user_id: str | None, name: str, title: str,
             description: str, tags: list[str]) -> dict[str, Any]:
    stamp = now_iso()
    return {
        "schema": 1,
        "layer": layer,
        "ownerUserId": owner_user_id,
        "name": name,
        "title": title,
        "description": description,
        "tags": list(tags),
        "createdAt": stamp,
        "updatedAt": stamp,
        "current": 0,
        "versions": [],
    }


def version_entry(meta: dict[str, Any], version: int) -> dict[str, Any] | None:
    for item in meta.get("versions") or []:
        if int(item.get("version") or 0) == int(version):
            return item
    return None


def open_version(meta: dict[str, Any]) -> dict[str, Any] | None:
    for item in meta.get("versions") or []:
        if item.get("status") in OPEN_STATUSES:
            return item
    return None


def max_version(meta: dict[str, Any]) -> int:
    return max((int(item.get("version") or 0) for item in meta.get("versions") or []),
               default=0)


def published_version(meta: dict[str, Any]) -> dict[str, Any] | None:
    current = int(meta.get("current") or 0)
    if current <= 0:
        return None
    item = version_entry(meta, current)
    if item is None or item.get("status") != "published":
        return None
    return item


def touch(meta: dict[str, Any]) -> dict[str, Any]:
    meta["updatedAt"] = now_iso()
    return meta
