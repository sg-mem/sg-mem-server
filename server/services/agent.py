"""Decision/Agent 用例。"""

from __future__ import annotations

from typing import Any

from server.domain import access
from server.domain import agent as agent_mod

from .common import effective_config, vectors_path


def decide(*, data_root: str, app_config: dict[str, Any], ctx: access.SpaceIdentity,
           body: dict[str, Any], record: bool = False) -> dict[str, Any]:
    libraries = access.libraries(ctx.space_dir, ctx)
    result = agent_mod.decide(ctx.space_dir, body, effective_config(app_config, ctx.space), libraries,
                              vectors_path(data_root, ctx.space_id), record=record,
                              author=ctx.user_id, author_name=ctx.user_name)
    result["spaceId"] = ctx.space_id
    return result


def decide_for_admin(*, data_root: str, app_config: dict[str, Any], ctx: access.SpaceIdentity,
                     body: dict[str, Any]) -> dict[str, Any]:
    libraries = access.libraries(ctx.space_dir, ctx)
    layer = access.write_layer(ctx, body.get("layer"))
    result = agent_mod.decide(ctx.space_dir, body, effective_config(app_config, ctx.space), libraries,
                              vectors_path(data_root, ctx.space_id), layer=layer,
                              author=ctx.user_id, author_name=ctx.user_name)
    result["spaceId"] = ctx.space_id
    return result
