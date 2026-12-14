"""client API：DSH 插件 / CLI / MCP 客户端使用，require_client 鉴权。

凭证是用户 API key，绑定的空间决定读写位置；空间来自请求头 / URL，单关联 key 可省略。
响应统一带 ``spaceId``，便于客户端断言写到了哪个空间。
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Request

from server.api.auth import require_client
from server.api.http_utils import json_body, result_response, sse_response
from server.core.errors import ApiError
from server.services import agent as agent_service
from server.services import capture as capture_service
from server.services import memory as memory_service


VERSION = "0.6.0"

router = APIRouter(prefix="/api/v1", tags=["client"])


@router.get("/spaces")
async def list_spaces(request: Request, ctx=Depends(require_client)) -> Any:
    return memory_service.list_spaces(data_root=request.app.state.config["data_dir"], ctx=ctx)


@router.get("/space")
async def current_space(ctx=Depends(require_client)) -> Any:
    return memory_service.current_space(ctx=ctx)


@router.post("/scope")
async def resolve_scope(request: Request, ctx=Depends(require_client)) -> Any:
    """解析请求体的作用域并回显（不读记忆、不写盘）。"""
    return result_response(memory_service.resolve_scope(body=await json_body(request), space_id=ctx.space_id))


@router.post("/memory/write")
async def memory_write(request: Request, ctx=Depends(require_client)) -> Any:
    return result_response(memory_service.write_memory(ctx=ctx, body=await json_body(request)))


@router.post("/memory/read")
async def memory_read(request: Request, ctx=Depends(require_client)) -> Any:
    body = await json_body(request)
    try:
        result = memory_service.read_memory(ctx=ctx, body=body)
    except ApiError as error:
        return result_response({"ok": False, "error": error.code, "message": error.message})
    return result_response(result)


@router.post("/memory/edit")
async def memory_edit(request: Request, ctx=Depends(require_client)) -> Any:
    return result_response(memory_service.edit_memory(ctx=ctx, body=await json_body(request)))


@router.post("/memory/search")
async def memory_search(request: Request, ctx=Depends(require_client)) -> Any:
    return result_response(memory_service.search_memory(
        data_root=request.app.state.config["data_dir"],
        app_config=request.app.state.config,
        ctx=ctx, body=await json_body(request)))


@router.post("/memory/list")
async def memory_list(request: Request, ctx=Depends(require_client)) -> Any:
    return result_response(memory_service.list_memory(ctx=ctx, body=await json_body(request)))


@router.post("/memory/forget")
async def memory_forget(request: Request, ctx=Depends(require_client)) -> Any:
    return result_response(memory_service.forget_memory(
        data_root=request.app.state.config["data_dir"], ctx=ctx, body=await json_body(request),
        actor_kind="api_key", actor_user_id=ctx.user_id, api_key_id=ctx.key_id,
        require_reason_for_others=False))


@router.post("/memory/overview")
async def memory_overview(ctx=Depends(require_client)) -> Any:
    return result_response(memory_service.overview_memory(ctx=ctx))


@router.post("/memory/share")
async def memory_share(request: Request, ctx=Depends(require_client)) -> Any:
    return result_response(memory_service.share_memory(
        data_root=request.app.state.config["data_dir"], ctx=ctx, body=await json_body(request),
        actor_kind="api_key", actor_user_id=ctx.user_id, api_key_id=ctx.key_id,
        audit=True, require_write=True))


@router.post("/memory/reflect")
async def memory_reflect(request: Request, ctx=Depends(require_client)) -> Any:
    return result_response(memory_service.reflect_memory(
        data_root=request.app.state.config["data_dir"],
        app_config=request.app.state.config,
        ctx=ctx, body=await json_body(request)))


@router.post("/agent/chat")
async def agent_chat(request: Request, ctx=Depends(require_client)) -> Any:
    """服务器端 agent：带工具循环的记忆问答（多轮 history 由客户端回传）。"""
    return result_response(agent_service.chat(
        data_root=request.app.state.config["data_dir"],
        app_config=request.app.state.config,
        ctx=ctx, body=await json_body(request)))


@router.post("/agent/chat/stream")
async def agent_chat_stream(request: Request, ctx=Depends(require_client)) -> Any:
    """服务器端 agent 的流式接口（SSE）：思考/正文/工具步骤/最终结果。"""
    body = await json_body(request)
    events = agent_service.stream_chat(data_root=request.app.state.config["data_dir"],
                                       app_config=request.app.state.config, ctx=ctx, body=body)
    return await sse_response(request, events)


@router.get("/agent/sessions")
async def agent_sessions(request: Request, q: str | None = None, limit: int = 50,
                         offset: int = 0, ctx=Depends(require_client)) -> Any:
    return result_response(agent_service.list_sessions(
        data_root=request.app.state.config["data_dir"], ctx=ctx,
        limit=limit, offset=offset, query=q))


@router.post("/agent/sessions")
async def agent_session_create(request: Request, ctx=Depends(require_client)) -> Any:
    return result_response(agent_service.create_session(
        data_root=request.app.state.config["data_dir"], ctx=ctx,
        body=await json_body(request, allow_empty=True)))


@router.patch("/agent/sessions/{session_id}")
async def agent_session_rename(request: Request, session_id: str,
                               ctx=Depends(require_client)) -> Any:
    return result_response(agent_service.rename_session(
        data_root=request.app.state.config["data_dir"], ctx=ctx, session_id=session_id,
        body=await json_body(request)))


@router.delete("/agent/sessions/{session_id}")
async def agent_session_delete(request: Request, session_id: str,
                               ctx=Depends(require_client)) -> Any:
    return result_response(agent_service.delete_session(
        data_root=request.app.state.config["data_dir"], ctx=ctx, session_id=session_id))


@router.post("/agent/sessions/{session_id}/truncate")
async def agent_session_truncate(request: Request, session_id: str,
                                 ctx=Depends(require_client)) -> Any:
    return result_response(agent_service.truncate_session(
        data_root=request.app.state.config["data_dir"], ctx=ctx, session_id=session_id,
        body=await json_body(request)))


@router.get("/agent/sessions/{session_id}/messages")
async def agent_session_messages(request: Request, session_id: str,
                                 ctx=Depends(require_client)) -> Any:
    return result_response(agent_service.session_messages(
        data_root=request.app.state.config["data_dir"], ctx=ctx, session_id=session_id))


@router.post("/memory/recall")
async def memory_recall(request: Request, ctx=Depends(require_client)) -> Any:
    """会话开始召回：记忆片段 + 人物画像（soul）；不调 LLM。"""
    return result_response(memory_service.recall_memory(
        data_root=request.app.state.config["data_dir"],
        app_config=request.app.state.config,
        ctx=ctx, body=await json_body(request)))


@router.post("/memory/soul")
async def memory_soul_read(request: Request, ctx=Depends(require_client)) -> Any:
    """读人物画像；与记忆条目分开，不参与检索。"""
    return result_response(memory_service.read_soul(ctx=ctx, body=await json_body(request)))


@router.post("/memory/soul/write")
async def memory_soul_write(request: Request, ctx=Depends(require_client)) -> Any:
    """提交画像信息：服务器 agent 合并进 SOUL.md（一次请求完成，不落队列）。"""
    return result_response(memory_service.write_soul(
        data_root=request.app.state.config["data_dir"],
        app_config=request.app.state.config,
        ctx=ctx, body=await json_body(request),
        actor_kind="api_key", api_key_id=ctx.key_id))


@router.post("/decision/solve")
async def decision_solve(request: Request, ctx=Depends(require_client)) -> Any:
    """服务器端决策：检索记忆 + LLM 选择，只返回结论，不落库。"""
    return result_response(agent_service.decide(
        data_root=request.app.state.config["data_dir"],
        app_config=request.app.state.config,
        ctx=ctx, body=await json_body(request), record=False))


@router.post("/capture")
async def capture_endpoint(request: Request, ctx=Depends(require_client)) -> Any:
    return result_response(capture_service.capture_event(
        app_config=request.app.state.config,
        ctx=ctx, body=await json_body(request)))
