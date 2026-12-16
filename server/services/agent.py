"""Decision/Agent 用例。"""

from __future__ import annotations

from typing import Any

from server.core.errors import ApiError
from server.core.settings import space_language
from server.domain import access
from server.domain import agent as agent_mod
from server.domain import agent_loop
from server.repositories import agent_sessions

from .common import effective_config, vectors_path


def decide(*, data_root: str, app_config: dict[str, Any], ctx: access.SpaceIdentity,
           body: dict[str, Any], record: bool = False) -> dict[str, Any]:
    libraries = access.libraries(ctx.space_dir, ctx)
    result = agent_mod.decide(ctx.space_dir, body, effective_config(app_config, ctx.space), libraries,
                              vectors_path(data_root, ctx.space_id), record=record,
                              author=ctx.user_id, author_name=ctx.user_name,
                              language=space_language(ctx.space))
    result["spaceId"] = ctx.space_id
    return result


def decide_for_admin(*, data_root: str, app_config: dict[str, Any], ctx: access.SpaceIdentity,
                     body: dict[str, Any]) -> dict[str, Any]:
    libraries = access.libraries(ctx.space_dir, ctx)
    layer = access.write_layer(ctx, body.get("layer"))
    result = agent_mod.decide(ctx.space_dir, body, effective_config(app_config, ctx.space), libraries,
                              vectors_path(data_root, ctx.space_id), layer=layer,
                              author=ctx.user_id, author_name=ctx.user_name,
                              language=space_language(ctx.space))
    result["spaceId"] = ctx.space_id
    return result


def chat(*, data_root: str, app_config: dict[str, Any], ctx: access.SpaceIdentity,
         body: dict[str, Any]) -> dict[str, Any]:
    """工具循环对话：LLM 自行调用记忆工具检索后回答（agent 未启用则降级为检索）。"""
    config = effective_config(app_config, ctx.space)
    libraries = access.libraries(ctx.space_dir, ctx)
    session_id = str(body.get("sessionId") or "").strip()
    if session_id:
        if agent_sessions.get_session(data_root, session_id, ctx.space_id, ctx.user_id) is None:
            raise ApiError("not_found", "会话不存在或不属于当前空间")
        if not _acquire_session(data_root, session_id, ctx):
            raise ApiError("conflict", "这个会话正在生成回答，请等上一轮结束或开新对话")
    try:
        result = agent_loop.chat(ctx.space_dir, body, config, libraries,
                                 vectors_path(data_root, ctx.space_id), identity=ctx,
                                 language=space_language(ctx.space))
        result["spaceId"] = ctx.space_id
        if session_id:
            agent_sessions.append_message(data_root, session_id, ctx.space_id, ctx.user_id,
                                          role="user",
                                          content=str(body.get("message") or "")[:4000])
            agent_sessions.append_message(
                data_root, session_id, ctx.space_id, ctx.user_id, role="assistant",
                content=str(result.get("answer") or ""),
                steps=result.get("steps") or [], citations=result.get("citations") or [],
                evidence=result.get("evidence") or [], note=result.get("note"),
                interrupted=False)
        return result
    finally:
        if session_id:
            _release_session(data_root, session_id)


def stream_chat(*, data_root: str, app_config: dict[str, Any], ctx: access.SpaceIdentity,
                body: dict[str, Any]):
    """工具循环的流式版本：返回 SSE 事件生成器；带 sessionId 时把这一轮落库。"""
    session_id = str(body.get("sessionId") or "").strip()
    if session_id:
        if agent_sessions.get_session(data_root, session_id, ctx.space_id,
                                      ctx.user_id) is None:
            raise ApiError("not_found", "会话不存在或不属于当前空间")
        if not _acquire_session(data_root, session_id, ctx):
            raise ApiError("conflict", "这个会话正在生成回答，请等上一轮结束或开新对话")
    config = effective_config(app_config, ctx.space)
    libraries = access.libraries(ctx.space_dir, ctx)
    events = agent_loop.stream_chat(ctx.space_dir, body, config, libraries,
                                    vectors_path(data_root, ctx.space_id), identity=ctx,
                                    language=space_language(ctx.space))
    if not session_id:
        return events
    return _guarded_stream(
        _persist_stream(events, data_root, session_id, ctx, str(body.get("message") or "")),
        data_root, session_id)


SESSION_LOCK_TTL = 15 * 60


def _acquire_session(data_root: str, session_id: str, ctx: access.SpaceIdentity) -> bool:
    return agent_sessions.try_lock_session(data_root, session_id, ctx.space_id, ctx.user_id,
                                           SESSION_LOCK_TTL)


def _release_session(data_root: str, session_id: str) -> None:
    agent_sessions.unlock_session(data_root, session_id)


def _guarded_stream(events, data_root: str, session_id: str):
    """包一层：生成结束/断开时释放会话锁。"""
    try:
        yield from events
    finally:
        _release_session(data_root, session_id)


def list_sessions(*, data_root: str, ctx: access.SpaceIdentity, limit: int = 50,
                  offset: int = 0, query: str | None = None) -> dict[str, Any]:
    return {"ok": True,
            "total": agent_sessions.count_sessions(data_root, ctx.space_id, ctx.user_id, query),
            "sessions": agent_sessions.list_sessions(data_root, ctx.space_id, ctx.user_id,
                                                     limit=limit, offset=offset, query=query)}


def create_session(*, data_root: str, ctx: access.SpaceIdentity, body: dict[str, Any]) -> dict[str, Any]:
    title = str(body.get("title") or "新对话")
    session = agent_sessions.create_session(data_root, ctx.space_id, ctx.user_id, title)
    return {"ok": True, "session": session}


def rename_session(*, data_root: str, ctx: access.SpaceIdentity, session_id: str,
                   body: dict[str, Any]) -> dict[str, Any]:
    session = agent_sessions.rename_session(data_root, session_id, ctx.space_id, ctx.user_id,
                                            str(body.get("title") or ""))
    if session is None:
        raise ApiError("not_found", "会话不存在或标题为空")
    return {"ok": True, "session": session}


def delete_session(*, data_root: str, ctx: access.SpaceIdentity, session_id: str) -> dict[str, Any]:
    if not agent_sessions.delete_session(data_root, session_id, ctx.space_id, ctx.user_id):
        raise ApiError("not_found", "会话不存在")
    return {"ok": True}


def truncate_session(*, data_root: str, ctx: access.SpaceIdentity, session_id: str,
                     body: dict[str, Any]) -> dict[str, Any]:
    if agent_sessions.get_session(data_root, session_id, ctx.space_id, ctx.user_id) is None:
        raise ApiError("not_found", "会话不存在")
    keep = body.get("keep")
    keep = int(keep) if isinstance(keep, (int, float)) else 0
    deleted = agent_sessions.truncate_messages(data_root, session_id, ctx.space_id,
                                               ctx.user_id, keep)
    return {"ok": True, "deleted": deleted}


def session_messages(*, data_root: str, ctx: access.SpaceIdentity, session_id: str) -> dict[str, Any]:
    session = agent_sessions.get_session(data_root, session_id, ctx.space_id, ctx.user_id)
    if session is None:
        raise ApiError("not_found", "会话不存在")
    return {"ok": True, "session": session,
            "messages": agent_sessions.list_messages(data_root, session_id, ctx.space_id,
                                                     ctx.user_id)}


def _persist_stream(events, data_root: str, session_id: str, ctx: access.SpaceIdentity,
                    user_text: str):
    """把一轮对话落库：用户消息立即写，回答在 done 时写；中途断开写「未完成」。"""
    if user_text.strip():
        # 上一轮只有提问、回答没落库（例如刷新后从这条重试）：复用已有提问，避免重复。
        if agent_sessions.last_message_role(data_root, session_id) != "user":
            agent_sessions.append_message(data_root, session_id, ctx.space_id, ctx.user_id,
                                          role="user", content=user_text[:4000])
    content: list[str] = []
    reasoning: list[str] = []
    steps: list[dict[str, Any]] = []
    saved = False
    try:
        for event in events:
            if event["event"] == "content":
                content.append(str(event["data"].get("delta") or ""))
            elif event["event"] == "reasoning":
                reasoning.append(str(event["data"].get("delta") or ""))
            elif event["event"] == "step":
                steps.append(dict(event["data"]))
            if event["event"] == "done":
                data = event["data"] or {}
                answer = str(data.get("answer") or "".join(content))
                agent_sessions.append_message(
                    data_root, session_id, ctx.space_id, ctx.user_id, role="assistant",
                    content=answer, reasoning="".join(reasoning),
                    steps=data.get("steps") or steps,
                    citations=data.get("citations") or [],
                    evidence=data.get("evidence") or [],
                    note=data.get("note"),
                    interrupted=False)
                saved = True
            yield event
    finally:
        if not saved:
            agent_sessions.append_message(
                data_root, session_id, ctx.space_id, ctx.user_id, role="assistant",
                content="".join(content), reasoning="".join(reasoning),
                steps=steps, citations=[], evidence=[], note=None, interrupted=True)
