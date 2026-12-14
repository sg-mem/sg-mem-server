"""MCP-HTTP：协议/工具定义层（薄）；业务调 services。"""

from __future__ import annotations

import json
from typing import Any

from server.domain import access
from server.services import agent as agent_service
from server.services import memory as memory_service


PROTOCOL_VERSION = "2024-11-05"
SERVER_INFO = {"name": "sg-mem", "version": "0.3.0"}

TOOLS: list[dict[str, Any]] = [
    {
        "name": "memory_search",
        "description": "检索记忆库（关键词 + 可选向量融合）。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "type": {"type": "string", "description": "preference/entity/event/experience/note/resource/decision"},
                "tags": {"type": "array", "items": {"type": "string"}},
                "limit": {"type": "number"},
            },
            "required": ["query"],
        },
    },
    {
        "name": "memory_read",
        "description": "按 uri 读取一条记忆。",
        "inputSchema": {"type": "object", "properties": {"uri": {"type": "string"}}, "required": ["uri"]},
    },
    {
        "name": "memory_list",
        "description": "列出记忆条目（不含正文）。",
        "inputSchema": {"type": "object", "properties": {"type": {"type": "string"}, "limit": {"type": "number"}, "offset": {"type": "number"}}},
    },
    {
        "name": "memory_write",
        "description": "写一条记忆（同名默认拒绝，覆盖需 overwrite:true）。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "type": {"type": "string", "enum": ["preference", "entity", "event", "experience", "note", "resource"]},
                "title": {"type": "string"},
                "content": {"type": "string"},
                "tags": {"type": "array", "items": {"type": "string"}},
                "id": {"type": "string"},
                "confidence": {"type": "number"},
                "overwrite": {"type": "boolean"},
                "layer": {"type": "string", "enum": ["self", "space"], "description": "默认 self"},
            },
            "required": ["type", "title", "content"],
        },
    },
    {
        "name": "memory_edit",
        "description": "精确字符串替换一段记忆。",
        "inputSchema": {
            "type": "object",
            "properties": {"uri": {"type": "string"}, "old": {"type": "string"}, "new": {"type": "string"}, "replaceAll": {"type": "boolean"}},
            "required": ["uri", "old", "new"],
        },
    },
    {
        "name": "memory_forget",
        "description": "删除一条记忆（confirm:true 才执行；决策记录不可删）。",
        "inputSchema": {"type": "object", "properties": {"uri": {"type": "string"}, "confirm": {"type": "boolean"}}, "required": ["uri", "confirm"]},
    },
    {
        "name": "memory_agent",
        "description": "服务器端记忆 agent：工具循环回答问题（会自己检索/读取记忆并给出 steps/citations）。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "message": {"type": "string"},
                "history": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {"role": {"type": "string"}, "content": {"type": "string"}},
                    },
                },
                "maxSteps": {"type": "number"},
            },
            "required": ["message"],
        },
    },
    {
        "name": "memory_reflect",
        "description": "服务器端记忆 agent 召回：检索证据并（agent 可用时）由服务器 LLM 给出综合回答；未启用时降级为检索结果。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "question": {"type": "string"},
                "limit": {"type": "number"},
                "type": {"type": "string"},
            },
            "required": ["question"],
        },
    },
]

WRITE_TOOLS = {"memory_write", "memory_edit", "memory_forget"}


def tool_result(payload: dict[str, Any]) -> dict[str, Any]:
    text = json.dumps(payload, ensure_ascii=False, indent=1)
    return {"content": [{"type": "text", "text": text}], "isError": payload.get("ok") is False}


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
    if name == "memory_reflect":
        result = memory_service.reflect_memory(data_root=config["data_dir"], app_config=config, ctx=ctx, body=args)
        result.pop("spaceId", None)
        return result
    raise ValueError(f"未知工具：{name}")


def handle(ctx: access.SpaceIdentity, message: dict[str, Any], config: dict[str, Any]) -> tuple[dict[str, Any] | None, int]:
    """处理一条 JSON-RPC 消息，返回 ``(响应或 None, HTTP 状态码)``。"""
    method = message.get("method")
    msg_id = message.get("id")
    if msg_id is None:
        return None, 202
    try:
        if method == "initialize":
            result: Any = {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {"tools": {}},
                "serverInfo": SERVER_INFO,
            }
        elif method == "ping":
            result = {}
        elif method == "tools/list":
            result = {"tools": TOOLS}
        elif method == "tools/call":
            params = message.get("params") or {}
            name = str(params.get("name") or "")
            args = params.get("arguments") if isinstance(params.get("arguments"), dict) else {}
            try:
                payload = call_tool(ctx, name, args, config)
                result = tool_result(payload)
            except ValueError as exc:
                return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": -32601, "message": str(exc)}}, 200
        else:
            return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": -32601, "message": f"未知方法：{method}"}}, 200
    except Exception as exc:  # noqa: BLE001
        return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": -32603, "message": str(exc)}}, 200
    return {"jsonrpc": "2.0", "id": msg_id, "result": result}, 200
