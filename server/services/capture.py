"""Capture 用例。"""

from __future__ import annotations

from typing import Any

from server.domain import access
from server.domain import capture as capture_mod

from .common import effective_config


def capture_event(*, app_config: dict[str, Any], ctx: access.SpaceIdentity, body: dict[str, Any]) -> dict[str, Any]:
    access.require_write(ctx)
    effective = effective_config(app_config, ctx.space)
    result = capture_mod.store_capture(ctx.space_dir, ctx.user_id, body,
                                       effective.get("capture") or {}, effective.get("llm") or {},
                                       author_name=ctx.user_name, space_id=ctx.space_id)
    result["spaceId"] = ctx.space_id
    return result
