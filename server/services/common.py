"""服务层公共 helper（纯函数，无框架依赖）。"""

from __future__ import annotations

import os
from typing import Any

from server.core import providers


def vectors_path(data_root: str, space_id: str) -> str:
    return os.path.join(str(data_root), "state", "vectors", f"{space_id}.json")


def effective_config(app_config: dict[str, Any], ctx_space: dict[str, Any] | None) -> dict[str, Any]:
    return providers.config_for_space(ctx_space or {}, app_config)


def entry_payload(entry: dict[str, Any]) -> dict[str, Any]:
    return {
        "ok": True,
        "uri": entry["uri"], "type": entry["type"], "title": entry["title"],
        "tags": entry["tags"], "created": entry["created"], "updated": entry["updated"],
        "source": entry["source"], "confidence": entry["confidence"],
        "links": entry["links"], "content": entry["body"],
        "layer": entry.get("layer"), "author": entry.get("author"),
        "authorName": entry.get("authorName"),
        "copiedFrom": entry.get("copiedFrom"), "derived": entry.get("derived"),
        "reviewStatus": entry.get("reviewStatus"),
        "server": entry.get("server"), "pwd": entry.get("pwd"),
        "projectId": entry.get("projectId"),
    }
