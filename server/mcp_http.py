"""MCP-HTTP：官方 SDK FastMCP 的 Streamable HTTP 入口。

与独立 CLI 的 stdio MCP 区分：这里跑在服务端进程里，客户端用 HTTP POST /mcp。
协议由官方 SDK 提供，工具定义在 ``mcp_sdk.py``（8 个 client 工具）。

鉴权沿用服务端：请求必须带用户 API token；工具操作作用在该用户的记忆库。
"""

from __future__ import annotations

import json
import os
from typing import Any

import access
import agent
import memory_store
import providers
import search_store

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
        "name": "memory_query",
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
    {
        "name": "decision_answer",
        "description": "记录一条决策答案（不调用 LLM）：把问题、选项、选择/回答、理由落库为决策记录。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "question": {"type": "string"},
                "options": {"type": "array", "items": {"type": "string"}},
                "selected": {"type": ["string", "array"], "items": {"type": "string"}},
                "answer": {"type": ["string", "array"], "items": {"type": "string"}},
                "rationale": {"type": "string"},
                "confidence": {"type": "number"},
                "id": {"type": "string"},
                "layer": {"type": "string", "enum": ["self", "space"], "description": "默认 self"},
            },
            "required": ["question"],
        },
    },
]


def tool_result(payload: dict[str, Any]) -> dict[str, Any]:
    text = json.dumps(payload, ensure_ascii=False, indent=1)
    return {"content": [{"type": "text", "text": text}], "isError": payload.get("ok") is False}


WRITE_TOOLS = {"memory_write", "memory_edit", "memory_forget", "decision_answer"}


def _vectors_path(config: dict[str, Any], space_id: str) -> str:
    return os.path.join(str(config.get("data_dir") or ""), "state", "vectors", f"{space_id}.json")


def call_tool(ctx: access.SpaceIdentity, name: str, args: dict[str, Any],
              config: dict[str, Any]) -> dict[str, Any]:
    """执行一个工具；未知工具抛 ValueError。"""
    if name in WRITE_TOOLS and not ctx.can_write:
        return {"ok": False, "error": "forbidden", "message": "当前 key 只读，不能执行写操作"}
    effective = providers.config_for_space(ctx.space or {}, config)
    libraries = access.libraries(ctx.space_dir, ctx)
    if name == "memory_search":
        return search_store.search(ctx.space_dir, args, effective.get("embedding") or {},
                                   libraries=libraries,
                                   vectors_path=_vectors_path(config, ctx.space_id))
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
        return memory_store.list_entries(ctx.space_dir, args, libraries)
    if name == "memory_write":
        layer = access.write_layer(ctx, args.get("layer"))
        return memory_store.write_entry(ctx.space_dir, args, layer=layer,
                                        author=ctx.user_id, author_name=ctx.user_name)
    if name == "memory_edit":
        try:
            access.get_visible_entry(ctx.space_dir, ctx, str(args.get("uri") or ""), "edit")
        except Exception as error:
            return {"ok": False, "message": str(error)}
        return memory_store.edit_entry(ctx.space_dir, args)
    if name == "memory_forget":
        if args.get("confirm") is not True:
            return {"ok": False, "message": "删除必须显式传 confirm: true。"}
        try:
            entry = access.get_visible_entry(ctx.space_dir, ctx, str(args.get("uri") or ""), "delete")
        except Exception as error:
            return {"ok": False, "message": str(error)}
        if entry["layer"] == memory_store.LAYER_SELF and entry["author"] != ctx.user_id:
            return {"ok": False, "message": "key 不能代删他人个人层记忆"}
        return memory_store.forget_entry(ctx.space_dir, args)
    if name == "memory_query":
        return agent.memory_query(ctx.space_dir, args, effective, libraries,
                                  _vectors_path(config, ctx.space_id))
    if name == "decision_answer":
        layer = access.write_layer(ctx, args.get("layer"))
        return agent.record_answer(ctx.space_dir, args, layer=layer, author=ctx.user_id,
                                   author_name=ctx.user_name)
    raise ValueError(f"未知工具：{name}")


def handle(ctx: access.SpaceIdentity, message: dict[str, Any],
           config: dict[str, Any]) -> tuple[dict[str, Any] | None, int]:
    """处理一条 JSON-RPC 消息，返回 ``(响应或 None, HTTP 状态码)``。"""
    method = message.get("method")
    msg_id = message.get("id")
    if msg_id is None:
        # 通知（notifications/initialized 等）不需要响应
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
    except Exception as exc:  # noqa: BLE001 - JSON-RPC 内部错误
        return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": -32603, "message": str(exc)}}, 200
    return {"jsonrpc": "2.0", "id": msg_id, "result": result}, 200
