"""MCP 官方 SDK 接入：FastMCP 注册 7 工具，mount 到 /mcp。

鉴权由 app 层 middleware 完成，ClientContext 放在 scope["state"]["sg_mem_ctx"]；
工具通过 Context.request_context.request 读取，确保按用户目录隔离。
"""

from __future__ import annotations

from typing import Any

from mcp.server.fastmcp import Context, FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings

from server.mcp import http


def _ctx_from(context: Context) -> Any:
    request_context = context.request_context
    request = getattr(request_context, "request", None)
    if request is None:
        raise RuntimeError("MCP 请求上下文不可用")
    ctx = (request.scope.get("state") or {}).get("sg_mem_ctx")
    if ctx is None:
        raise RuntimeError("MCP 请求缺少鉴权上下文")
    return ctx


def _config_from(context: Context) -> dict[str, Any]:
    request_context = context.request_context
    request = getattr(request_context, "request", None)
    if request is None:
        raise RuntimeError("MCP 请求上下文不可用")
    config = (request.scope.get("state") or {}).get("sg_mem_config")
    if config is None:
        raise RuntimeError("MCP 请求缺少运行配置")
    return config


def _payload(result: dict[str, Any]) -> str:
    import json
    return json.dumps(result, ensure_ascii=False, indent=1)


def _tool(ctx: Any, name: str, args: dict[str, Any],
          config: dict[str, Any]) -> str:
    """调用工具；``ok:false`` 转成 MCP 工具错误（客户端可见 isError）。"""
    payload = http.call_tool(ctx, name, args, config)
    if payload.get("ok") is False:
        raise ToolError(_payload(payload))
    return _payload(payload)


def create_mcp_server() -> FastMCP:
    server = FastMCP(
        "sg-mem", stateless_http=True, json_response=True, streamable_http_path="/",
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
    )

    @server.tool(name="memory_search", description="检索记忆库（关键词 + 可选向量融合）。")
    async def memory_search(query: str, type: str | None = None, tags: list[str] | None = None,
                            limit: int | None = None, ctx: Context = None) -> str:  # noqa: A002
        args = {"query": query}
        if type is not None: args["type"] = type
        if tags is not None: args["tags"] = tags
        if limit is not None: args["limit"] = limit
        return _tool(_ctx_from(ctx), "memory_search", args, _config_from(ctx))

    @server.tool(name="memory_read", description="按 uri 读取一条记忆。")
    async def memory_read(uri: str, ctx: Context = None) -> str:
        return _tool(_ctx_from(ctx), "memory_read", {"uri": uri}, _config_from(ctx))

    @server.tool(name="memory_list", description="列出记忆条目（不含正文）。")
    async def memory_list(type: str | None = None, limit: int | None = None,
                          offset: int | None = None, ctx: Context = None) -> str:  # noqa: A002
        args: dict[str, Any] = {}
        if type is not None: args["type"] = type
        if limit is not None: args["limit"] = limit
        if offset is not None: args["offset"] = offset
        return _tool(_ctx_from(ctx), "memory_list", args, _config_from(ctx))

    @server.tool(name="memory_write", description="写一条记忆（同名默认拒绝，覆盖需 overwrite:true）。")
    async def memory_write(type: str, title: str, content: str, tags: list[str] | None = None,  # noqa: A002
                           id: str | None = None, confidence: float | None = None,
                           overwrite: bool | None = None, ctx: Context = None) -> str:  # noqa: A002
        args: dict[str, Any] = {"type": type, "title": title, "content": content}
        for key, value in (("tags", tags), ("id", id), ("confidence", confidence), ("overwrite", overwrite)):
            if value is not None:
                args[key] = value
        return _tool(_ctx_from(ctx), "memory_write", args, _config_from(ctx))

    @server.tool(name="memory_edit", description="精确字符串替换一段记忆。")
    async def memory_edit(uri: str, old: str, new: str, replaceAll: bool | None = None,  # noqa: N803
                          ctx: Context = None) -> str:
        args: dict[str, Any] = {"uri": uri, "old": old, "new": new}
        if replaceAll is not None: args["replaceAll"] = replaceAll
        return _tool(_ctx_from(ctx), "memory_edit", args, _config_from(ctx))

    @server.tool(name="memory_forget", description="删除一条记忆（confirm:true 才执行；决策记录不可删）。")
    async def memory_forget(uri: str, confirm: bool, ctx: Context = None) -> str:
        args = {"uri": uri, "confirm": confirm}
        return _tool(_ctx_from(ctx), "memory_forget", args, _config_from(ctx))

    @server.tool(name="memory_agent",
                 description="服务器端记忆 agent：工具循环回答，返回 steps/citations。")
    async def memory_agent(message: str, history: list[dict[str, Any]] | None = None,
                           maxSteps: int | None = None,  # noqa: N803
                           ctx: Context = None) -> str:
        args: dict[str, Any] = {"message": message}
        if history is not None: args["history"] = history
        if maxSteps is not None: args["maxSteps"] = maxSteps
        return _tool(_ctx_from(ctx), "memory_agent", args, _config_from(ctx))

    @server.tool(name="skill_search", description="检索已发布技能（团队 + 本人个人技能）。")
    async def skill_search(query: str, layer: str | None = None,
                           tags: list[str] | None = None, limit: int | None = None,
                           ctx: Context = None) -> str:
        args: dict[str, Any] = {"query": query}
        if layer is not None: args["layer"] = layer
        if tags is not None: args["tags"] = tags
        if limit is not None: args["limit"] = limit
        return _tool(_ctx_from(ctx), "skill_search", args, _config_from(ctx))

    @server.tool(name="skill_read", description="读取一条已发布技能的元信息与正文。")
    async def skill_read(name: str, layer: str | None = None, ctx: Context = None) -> str:
        args: dict[str, Any] = {"name": name}
        if layer is not None: args["layer"] = layer
        return _tool(_ctx_from(ctx), "skill_read", args, _config_from(ctx))

    @server.tool(name="skill_list", description="列出已发布技能（团队 + 本人个人技能）。")
    async def skill_list(layer: str | None = None, limit: int | None = None,
                         offset: int | None = None, tag: str | None = None,
                         ctx: Context = None) -> str:
        args: dict[str, Any] = {}
        if layer is not None: args["layer"] = layer
        if limit is not None: args["limit"] = limit
        if offset is not None: args["offset"] = offset
        if tag is not None: args["tag"] = tag
        return _tool(_ctx_from(ctx), "skill_list", args, _config_from(ctx))

    @server.tool(name="memory_reflect", description="服务器端记忆 agent 召回；未启用 LLM 时降级为检索。")
    async def memory_reflect(question: str, limit: int | None = None, type: str | None = None,  # noqa: A002
                           ctx: Context = None) -> str:
        args: dict[str, Any] = {"question": question}
        if limit is not None: args["limit"] = limit
        if type is not None: args["type"] = type
        return _tool(_ctx_from(ctx), "memory_reflect", args, _config_from(ctx))

    return server
