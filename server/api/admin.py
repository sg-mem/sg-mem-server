"""admin API：管理台使用，session 鉴权，前缀 /admin/api（薄入口）。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse, RedirectResponse, Response

from server.api.auth import (ADMIN_COOKIE, SessionContext, extract_space_id, is_loopback,
                             require_session, require_system_admin, resolve_admin_space,
                             resolve_space_scope, session_ttl, try_session)
from server.api.http_utils import json_body, result_response, sse_response
from server.core.errors import ApiError
from server.services import admin_ops as admin_service
from server.services import agent as agent_service
from server.services import memory as memory_service
from server.services import spaces as spaces_service
from server.services import users as users_service

router = APIRouter(prefix="/admin", tags=["admin"])


def _config(request: Request) -> dict[str, Any]:
    return request.app.state.config


def _data_root(request: Request) -> str:
    return str(request.app.state.config["data_dir"])


# ---------------------------------------------------------------------------
# 初始化 / 会话
# ---------------------------------------------------------------------------

@router.get("/api/bootstrap/status")
async def bootstrap_status(request: Request) -> Any:
    return JSONResponse(users_service.bootstrap_status(config=_config(request)))


@router.post("/api/bootstrap/init-admin")
async def bootstrap_init_admin(request: Request) -> Any:
    body = await json_body(request)
    result = users_service.bootstrap_init_admin(config=_config(request), body=body, is_loopback=is_loopback(request))
    return JSONResponse(result)


@router.post("/api/auth/login")
async def admin_auth_login(request: Request) -> Any:
    body = await json_body(request)
    config = _config(request)
    guard = request.app.state.login_guard
    login_key = (request.client.host if request.client else "",
                 str(body.get("name") or "").strip().lower())
    retry_after = guard.retry_after(login_key)
    if retry_after:
        raise ApiError("too_many_attempts",
                       f"登录尝试过于频繁，请 {retry_after} 秒后再试", status=429)
    try:
        user = users_service.login_user(data_root=config["data_dir"], body=body)
    except ApiError as error:
        if error.code == "invalid_credentials":
            guard.fail(login_key)
        raise
    guard.success(login_key)
    sessions = request.app.state.sessions
    token, expires = sessions.create(user["id"])
    response = JSONResponse({"ok": True, "user": user, "token": token, "expiresAt": expires})
    response.set_cookie(ADMIN_COOKIE, token, httponly=True, samesite="strict",
                        secure=request.url.scheme == "https", path="/",
                        max_age=int(session_ttl(config)))
    return response


@router.post("/api/auth/logout")
async def admin_auth_logout(request: Request) -> Any:
    token = request.cookies.get(ADMIN_COOKIE) or (request.headers.get("authorization") or "")[7:].strip()
    request.app.state.sessions.revoke(token)
    response = JSONResponse({"ok": True})
    response.delete_cookie(ADMIN_COOKIE)
    return response


@router.get("/api/auth/session")
async def admin_auth_session(request: Request) -> Any:
    ctx = try_session(request)
    return JSONResponse(users_service.session_payload(config=_config(request), ctx=ctx))


# ---------------------------------------------------------------------------
# 用户（系统管理员）
# ---------------------------------------------------------------------------

@router.get("/api/users")
async def list_users(request: Request, _session: SessionContext = Depends(require_system_admin)) -> Any:
    return JSONResponse(users_service.list_users(data_root=_data_root(request)))


@router.post("/api/users")
async def create_user(request: Request, session: SessionContext = Depends(require_system_admin)) -> Any:
    result = users_service.create_user(data_root=_data_root(request), body=await json_body(request), actor_user_id=session.user_id)
    return JSONResponse(result)


@router.patch("/api/users/{user_id}")
async def patch_user(request: Request, user_id: str, session: SessionContext = Depends(require_system_admin)) -> Any:
    return JSONResponse(users_service.patch_user(data_root=_data_root(request), user_id=user_id,
                                                 body=await json_body(request), actor_user_id=session.user_id))


@router.post("/api/users/{user_id}/password")
async def set_user_password(request: Request, user_id: str, session: SessionContext = Depends(require_system_admin)) -> Any:
    result = users_service.set_user_password(data_root=_data_root(request), user_id=user_id,
                                             body=await json_body(request), actor_user_id=session.user_id)
    request.app.state.sessions.revoke_user(
        user_id, keep_token=session.session_id if user_id == session.user_id else None)
    return result_response(result)


@router.delete("/api/users/{user_id}")
async def delete_user(request: Request, user_id: str, session: SessionContext = Depends(require_system_admin)) -> Any:
    return result_response(users_service.delete_user(data_root=_data_root(request), user_id=user_id, actor_user_id=session.user_id))


# ---------------------------------------------------------------------------
# 当前账号
# ---------------------------------------------------------------------------

@router.patch("/api/me/nickname")
async def set_my_nickname(request: Request, session: SessionContext = Depends(require_session)) -> Any:
    return JSONResponse(users_service.set_my_nickname(
        data_root=_data_root(request), session=session, body=await json_body(request)))


@router.patch("/api/me/locale")
async def set_my_locale(request: Request, session: SessionContext = Depends(require_session)) -> Any:
    return JSONResponse(users_service.set_my_locale(
        data_root=_data_root(request), session=session, body=await json_body(request)))


# ---------------------------------------------------------------------------
# 系统配置 / 模型
# ---------------------------------------------------------------------------

@router.get("/api/embedding")
async def embedding_status(request: Request, _session: SessionContext = Depends(require_system_admin)) -> Any:
    return JSONResponse(admin_service.embedding_view(_config(request)))


@router.post("/api/embedding/download")
async def embedding_download(request: Request, _session: SessionContext = Depends(require_system_admin)) -> Any:
    return JSONResponse(admin_service.embedding_download(config=_config(request), body=await json_body(request)))


@router.post("/api/embedding/remove")
async def embedding_remove(request: Request, _session: SessionContext = Depends(require_system_admin)) -> Any:
    return JSONResponse(admin_service.embedding_remove(config=_config(request), body=await json_body(request)))


@router.post("/api/config/probe")
async def config_probe(request: Request, _session: SessionContext = Depends(require_system_admin)) -> Any:
    return JSONResponse(admin_service.config_probe(config=_config(request), body=await json_body(request)))


@router.get("/api/config")
async def read_config(request: Request, _session: SessionContext = Depends(require_system_admin)) -> Any:
    return JSONResponse(admin_service.read_config(config=_config(request)))


@router.post("/api/config")
async def apply_config(request: Request, session: SessionContext = Depends(require_system_admin)) -> Any:
    result, new_config = admin_service.apply_config(config=_config(request), body=await json_body(request), actor_user_id=session.user_id)
    if new_config is not None:
        request.app.state.config = new_config
    return JSONResponse(result)


@router.post("/api/restart")
async def restart(request: Request, _session: SessionContext = Depends(require_system_admin)) -> Any:
    return JSONResponse(admin_service.restart_service(restart_callback=getattr(request.app.state, "restart", None)))


# ---------------------------------------------------------------------------
# 健康 / 统计 / 审计
# ---------------------------------------------------------------------------

@router.get("/api/health")
async def admin_health(request: Request, _session: SessionContext = Depends(require_system_admin)) -> Any:
    return JSONResponse(admin_service.health(config=_config(request)))


@router.get("/api/stats")
async def admin_stats(request: Request, _session: SessionContext = Depends(require_system_admin)) -> Any:
    return JSONResponse(admin_service.stats(data_root=_data_root(request)))


@router.get("/api/audit")
async def admin_audit(request: Request, limit: int = 100, spaceId: str | None = None,
                      _session: SessionContext = Depends(require_system_admin)) -> Any:
    return JSONResponse(admin_service.audit_list(data_root=_data_root(request), limit=limit, space_id=spaceId))


@router.get("/api/observability/summary")
async def observability_summary(request: Request, hours: int = 24, _session: SessionContext = Depends(require_system_admin)) -> Any:
    return JSONResponse(admin_service.observability_summary(data_root=_data_root(request), hours=hours))


@router.get("/api/observability/llm")
async def observability_llm(request: Request, limit: int = 100, offset: int = 0, status: str | None = None,
                            scope: str | None = None, spaceId: str | None = None,
                            _session: SessionContext = Depends(require_system_admin)) -> Any:
    return JSONResponse(admin_service.observability_llm(data_root=_data_root(request), limit=limit, offset=offset,
                                                        status=status, scope=scope, space_id=spaceId))


@router.get("/api/observability/llm/{call_id}")
async def observability_llm_detail(request: Request, call_id: int,
                                   _session: SessionContext = Depends(require_system_admin)) -> Any:
    return JSONResponse(admin_service.observability_llm_detail(data_root=_data_root(request),
                                                               call_id=call_id))


@router.get("/api/observability/embed/{call_id}")
async def observability_embed_detail(request: Request, call_id: int,
                                     _session: SessionContext = Depends(require_system_admin)) -> Any:
    return JSONResponse(admin_service.observability_embed_detail(data_root=_data_root(request),
                                                                 call_id=call_id))


@router.get("/api/observability/embed")
async def observability_embed(request: Request, limit: int = 100, offset: int = 0, status: str | None = None,
                              scope: str | None = None, spaceId: str | None = None,
                              _session: SessionContext = Depends(require_system_admin)) -> Any:
    return JSONResponse(admin_service.observability_embed(data_root=_data_root(request), limit=limit, offset=offset,
                                                          status=status, scope=scope, space_id=spaceId))


@router.get("/api/observability/queues")
async def observability_queues(request: Request, _session: SessionContext = Depends(require_system_admin)) -> Any:
    return JSONResponse(admin_service.observability_queues(config=_config(request)))


# ---------------------------------------------------------------------------
# 记忆（当前空间，session）
# ---------------------------------------------------------------------------

@router.get("/api/current-space")
async def current_space(request: Request, session: SessionContext = Depends(require_session)) -> Any:
    try:
        result = spaces_service.resolve_current_space(
            data_root=_data_root(request), session=session,
            requested_space_id=extract_space_id(request),
            resolve_identity=lambda sid: resolve_space_scope(request, sid))
    except Exception as error:
        if isinstance(error, ApiError):
            return JSONResponse(error.payload(), status_code=error.status)
        raise
    return JSONResponse(result)


@router.post("/api/memory/search")
async def admin_memory_search(request: Request, ctx: access.SpaceIdentity = Depends(resolve_admin_space)) -> Any:
    return result_response(memory_service.search_memory(data_root=_data_root(request), app_config=_config(request), ctx=ctx, body=await json_body(request)))


@router.post("/api/memory/list")
async def admin_memory_list(request: Request, ctx: access.SpaceIdentity = Depends(resolve_admin_space)) -> Any:
    return result_response(memory_service.list_memory(ctx=ctx, body=await json_body(request)))


@router.post("/api/memory/read")
async def admin_memory_read(request: Request, ctx: access.SpaceIdentity = Depends(resolve_admin_space)) -> Any:
    try:
        result = memory_service.read_memory(ctx=ctx, body=await json_body(request), admin=True)
    except ApiError as error:
        return result_response(error.payload())
    return result_response(result)


@router.post("/api/memory/edit")
async def admin_memory_edit(request: Request, ctx: access.SpaceIdentity = Depends(resolve_admin_space)) -> Any:
    return result_response(memory_service.edit_memory(ctx=ctx, body=await json_body(request)))


@router.post("/api/memory/forget")
async def admin_memory_forget(request: Request, ctx: access.SpaceIdentity = Depends(resolve_admin_space)) -> Any:
    return result_response(memory_service.forget_memory(
        data_root=_data_root(request), ctx=ctx, body=await json_body(request),
        actor_kind="admin_session", actor_user_id=ctx.user_id, require_reason_for_others=True))


@router.post("/api/memory/share")
async def admin_memory_share(request: Request, ctx: access.SpaceIdentity = Depends(resolve_admin_space)) -> Any:
    return result_response(memory_service.share_memory(
        data_root=_data_root(request), ctx=ctx, body=await json_body(request),
        actor_kind="admin_session", actor_user_id=ctx.user_id, audit=True, require_write=False))


@router.post("/api/memory/overview")
async def admin_memory_overview(request: Request, ctx: access.SpaceIdentity = Depends(resolve_admin_space)) -> Any:
    return result_response(memory_service.overview_memory(ctx=ctx))


@router.post("/api/memory/tree")
async def admin_memory_tree(request: Request, ctx: access.SpaceIdentity = Depends(resolve_admin_space)) -> Any:
    return result_response(memory_service.memory_tree(ctx=ctx))


@router.post("/api/memory/reflect")
async def admin_memory_reflect(request: Request, ctx: access.SpaceIdentity = Depends(resolve_admin_space)) -> Any:
    return result_response(memory_service.reflect_memory(data_root=_data_root(request), app_config=_config(request), ctx=ctx, body=await json_body(request)))


@router.post("/api/agent/chat")
async def admin_agent_chat(request: Request,
                           ctx: access.SpaceIdentity = Depends(resolve_admin_space)) -> Any:
    """管理台 Agent Bot：工具循环 + 多轮 history（作用于当前空间）。"""
    return result_response(agent_service.chat(
        data_root=_data_root(request), app_config=_config(request), ctx=ctx,
        body=await json_body(request)))


@router.get("/api/agent/sessions")
async def admin_agent_sessions(request: Request, q: str | None = None, limit: int = 50,
                               offset: int = 0,
                               ctx: access.SpaceIdentity = Depends(resolve_admin_space)) -> Any:
    return result_response(agent_service.list_sessions(
        data_root=_data_root(request), ctx=ctx, limit=limit, offset=offset, query=q))


@router.post("/api/agent/sessions")
async def admin_agent_session_create(request: Request,
                                     ctx: access.SpaceIdentity = Depends(resolve_admin_space)) -> Any:
    return result_response(agent_service.create_session(
        data_root=_data_root(request), ctx=ctx, body=await json_body(request, allow_empty=True)))


@router.patch("/api/agent/sessions/{session_id}")
async def admin_agent_session_rename(request: Request, session_id: str,
                                     ctx: access.SpaceIdentity = Depends(resolve_admin_space)) -> Any:
    return result_response(agent_service.rename_session(
        data_root=_data_root(request), ctx=ctx, session_id=session_id,
        body=await json_body(request)))


@router.delete("/api/agent/sessions/{session_id}")
async def admin_agent_session_delete(request: Request, session_id: str,
                                     ctx: access.SpaceIdentity = Depends(resolve_admin_space)) -> Any:
    return result_response(agent_service.delete_session(
        data_root=_data_root(request), ctx=ctx, session_id=session_id))


@router.post("/api/agent/sessions/{session_id}/truncate")
async def admin_agent_session_truncate(request: Request, session_id: str,
                                       ctx: access.SpaceIdentity = Depends(resolve_admin_space)) -> Any:
    return result_response(agent_service.truncate_session(
        data_root=_data_root(request), ctx=ctx, session_id=session_id,
        body=await json_body(request)))


@router.get("/api/agent/sessions/{session_id}/messages")
async def admin_agent_session_messages(request: Request, session_id: str,
                                       ctx: access.SpaceIdentity = Depends(resolve_admin_space)) -> Any:
    return result_response(agent_service.session_messages(
        data_root=_data_root(request), ctx=ctx, session_id=session_id))


@router.post("/api/agent/chat/stream")
async def admin_agent_chat_stream(request: Request,
                                  ctx: access.SpaceIdentity = Depends(resolve_admin_space)) -> Any:
    """Agent Bot 的流式接口：SSE 推送思考/正文/工具步骤/最终结果。"""
    body = await json_body(request)
    events = agent_service.stream_chat(data_root=_data_root(request), app_config=_config(request),
                                        ctx=ctx, body=body)
    return await sse_response(request, events)


@router.post("/api/decision/solve")
async def admin_decision_solve(request: Request, ctx: access.SpaceIdentity = Depends(resolve_admin_space)) -> Any:
    return result_response(agent_service.decide_for_admin(data_root=_data_root(request), app_config=_config(request), ctx=ctx, body=await json_body(request)))


@router.get("/api/summary")
async def admin_summary(request: Request, _session: SessionContext = Depends(require_system_admin)) -> Any:
    return JSONResponse(admin_service.health(config=_config(request)))


@router.get("/page")
async def admin_page(request: Request) -> Response:
    return RedirectResponse("/admin", status_code=302)
