"""MCP-HTTP：协议/工具定义层（薄）；业务调 services。"""

from __future__ import annotations

from typing import Any

from server.domain import access
from server.services import agent as agent_service
from server.services import memory as memory_service
from server.services import skills as skills_service


WRITE_TOOLS = {"memory_write", "memory_edit", "memory_forget"}


def call_tool(ctx: access.SpaceIdentity, name: str, args: dict[str, Any], config: dict[str, Any]) -> dict[str, Any]:
    """执行一个工具；未知工具抛 ValueError。"""
    if name in WRITE_TOOLS and not ctx.can_write:
        return {"ok": False, "error": "forbidden", "message": "当前 key 只读，不能执行写操作"}
    if name == "memory_search":
        result = memory_service.search_memory(data_root=config["data_dir"], app_config=config, ctx=ctx, body=args)
        result.pop("spaceId", None)
        return result
    if name == "memory_read":
        try:
            entry = access.get_visible_entry(ctx.space_dir, ctx, str(args.get("uri") or ""), "read")
        except Exception:
            return {"ok": False, "message": f"记忆不存在或不可见：{args.get('uri')}"}
        return {
            "ok": True,
            "uri": entry["uri"], "type": entry["type"], "title": entry["title"],
            "tags": entry["tags"], "created": entry["created"], "updated": entry["updated"],
            "source": entry["source"], "confidence": entry["confidence"], "links": entry["links"],
            "content": entry["body"], "layer": entry.get("layer"),
            "author": entry.get("author"), "authorName": entry.get("authorName"),
        }
    if name == "memory_list":
        result = memory_service.list_memory(ctx=ctx, body=args)
        result.pop("spaceId", None)
        return result
    if name == "memory_write":
        result = memory_service.write_memory(ctx=ctx, body=args)
        result.pop("spaceId", None)
        return result
    if name == "memory_edit":
        try:
            result = memory_service.edit_memory(ctx=ctx, body=args)
        except Exception as error:
            return {"ok": False, "message": str(error)}
        result.pop("spaceId", None)
        return result
    if name == "memory_forget":
        if args.get("confirm") is not True:
            return {"ok": False, "message": "删除必须显式传 confirm: true。"}
        try:
            entry = access.get_visible_entry(ctx.space_dir, ctx, str(args.get("uri") or ""), "delete")
        except Exception as error:
            return {"ok": False, "message": str(error)}
        if entry["layer"] == "self" and entry["author"] != ctx.user_id:
            return {"ok": False, "message": "key 不能代删他人个人层记忆"}
        from server.repositories.memory_store import forget_entry
        result = forget_entry(ctx.space_dir, args)
        return result
    if name == "memory_agent":
        result = agent_service.chat(data_root=config["data_dir"], app_config=config,
                                    ctx=ctx, body=args)
        result.pop("spaceId", None)
        return result
    if name == "skill_search":
        result = skills_service.search_client(data_root=config["data_dir"], ctx=ctx, body=args)
        result.pop("spaceId", None)
        return result
    if name == "skill_read":
        result = skills_service.read_client(data_root=config["data_dir"], ctx=ctx, body=args,
                                            surface="mcp")
        result.pop("spaceId", None)
        return result
    if name == "skill_list":
        result = skills_service.list_client(data_root=config["data_dir"], ctx=ctx, body=args)
        result.pop("spaceId", None)
        return result
    if name == "memory_reflect":
        result = memory_service.reflect_memory(data_root=config["data_dir"], app_config=config, ctx=ctx, body=args)
        result.pop("spaceId", None)
        return result
    raise ValueError(f"未知工具：{name}")
