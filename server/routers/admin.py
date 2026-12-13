"""admin API：管理台使用，session 鉴权，前缀 /admin/api。

系统接口（配置/用户/回收站/运维）要求系统管理员；记忆接口作用在「当前空间」，
空间来自请求头/查询串，或用户唯一可见空间。
"""

from __future__ import annotations

import argparse
import os
import threading
from typing import Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse, RedirectResponse, Response

import access
import agent
import embeddings
import local_embed
import memory_store
import observability
import providers
import registry
import search_store
import config as config_module
import setup
import storage
from auth import (ADMIN_COOKIE, SessionContext, extract_space_id, is_loopback,
                  login, require_session, require_system_admin, resolve_admin_space,
                  resolve_space_scope, session_ttl, try_session)
from errors import ApiError, forbidden, invalid_argument, not_found
from http_utils import json_body, result_response

router = APIRouter(prefix="/admin", tags=["admin"])

VERSION = "0.6.0"


def _config(request: Request) -> dict[str, Any]:
    return request.app.state.config


def _data_root(request: Request) -> str:
    return str(request.app.state.config["data_dir"])


def _vectors_path(request: Request, space_id: str) -> str:
    return os.path.join(_data_root(request), "state", "vectors", f"{space_id}.json")


def _effective(request: Request, ctx: access.SpaceIdentity) -> dict[str, Any]:
    return providers.config_for_space(ctx.space or {}, _config(request))


# 本地模型下载任务：id -> {state, done, total, message}；进程内共享，前端轮询。
_DOWNLOADS: dict[str, dict[str, Any]] = {}
_DOWNLOAD_LOCK = threading.Lock()
_DOWNLOAD_MODEL_LOCK = threading.Lock()


def _download_state(model_id: str) -> dict[str, Any] | None:
    with _DOWNLOAD_LOCK:
        state = _DOWNLOADS.get(model_id)
        return dict(state) if state else None


def _set_download(model_id: str, **fields: Any) -> None:
    with _DOWNLOAD_LOCK:
        state = _DOWNLOADS.setdefault(model_id, {"state": "idle", "done": 0, "total": 0, "message": ""})
        state.update(fields)


def _start_download(model: dict[str, Any], root: str, mirror: str | None) -> None:
    def _run() -> None:
        try:
            local_embed.download(
                model, root,
                progress=lambda done, total: _set_download(model["id"], state="downloading",
                                                           done=done, total=total),
                mirror=mirror,
            )
            _set_download(model["id"], state="done", done=local_embed.total_bytes(model),
                          total=local_embed.total_bytes(model))
        except Exception as error:  # noqa: BLE001 - 失败原因回给前端
            _set_download(model["id"], state="error", message=str(error))

    with _DOWNLOAD_MODEL_LOCK:
        _set_download(model["id"], state="downloading", done=0,
                      total=local_embed.total_bytes(model), message="")
        threading.Thread(target=_run, daemon=True).start()


def _embedding_view(config: dict[str, Any]) -> dict[str, Any]:
    emb = config.get("embedding") if isinstance(config.get("embedding"), dict) else {}
    root = local_embed.model_root(emb, config["data_dir"])
    ready, reason = embeddings.embedding_ready(emb, config["data_dir"])
    active = str(emb.get("model") or "")
    models = []
    for entry in local_embed.catalog():
        view = local_embed.describe(entry, root, active)
        view["download"] = _download_state(entry["id"]) or {"state": "idle", "done": 0, "total": 0}
        models.append(view)
    dims = None
    for entry in local_embed.catalog():
        if entry["id"] == active:
            dims = entry["dims"]
    return {
        "ok": True,
        "enabled": bool(emb.get("enabled")),
        "provider": embeddings.provider_of(emb),
        "model": active,
        "dims": dims,
        "ready": ready,
        "reason": reason,
        "modelDir": root,
        "mirror": local_embed.DEFAULT_MIRROR,
        "models": models,
    }


def _restart(request: Request) -> None:
    callback = getattr(request.app.state, "restart", None)
    if callback is None:
        raise ApiError("internal", "当前运行模式不支持重启")
    threading.Thread(target=callback, daemon=True).start()


def _has_admin(data_root: str) -> bool:
    try:
        return any(user.get("role") == "admin" and user.get("status") == "active"
                   for user in registry.list_users(data_root))
    except Exception:
        return False


# ---------------------------------------------------------------------------
# 初始化 / 会话
# ---------------------------------------------------------------------------


@router.get("/api/bootstrap/status")
async def bootstrap_status(request: Request) -> Any:
    config = _config(request)
    file_cfg = setup.read_service_config(config["data_dir"], config.get("config_path"))
    return JSONResponse({"ok": True, "hasAdmin": _has_admin(config["data_dir"]),
                         "setupCompleted": setup.completed(file_cfg)})


@router.post("/api/bootstrap/init-admin")
async def bootstrap_init_admin(request: Request) -> Any:
    config = _config(request)
    if not is_loopback(request):
        raise forbidden("初始化管理员只允许回环地址访问")
    if _has_admin(config["data_dir"]):
        raise forbidden("管理员已初始化，请直接登录")
    body = await json_body(request)
    result = setup.bootstrap_admin(config, str(body.get("name") or "admin"),
                                   str(body.get("password") or ""))
    return JSONResponse(result)


@router.post("/api/auth/login")
async def admin_auth_login(request: Request) -> Any:
    body = await json_body(request)
    config = _config(request)
    user = login(config["data_dir"], str(body.get("name") or ""),
                 str(body.get("password") or ""))
    sessions = request.app.state.sessions
    token, expires = sessions.create(user["id"])
    response = JSONResponse({"ok": True, "user": user, "token": token,
                             "expiresAt": expires})
    response.set_cookie(ADMIN_COOKIE, token, httponly=True, samesite="strict",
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
    config = _config(request)
    ctx = try_session(request)
    file_cfg = setup.read_service_config(config["data_dir"], config.get("config_path"))
    return JSONResponse({"ok": True, "hasAdmin": _has_admin(config["data_dir"]),
                         "setupCompleted": setup.completed(file_cfg),
                         "user": ctx.user if ctx else None,
                         "expiresAt": ctx.expires_at if ctx else None})


# ---------------------------------------------------------------------------
# 用户（系统管理员）
# ---------------------------------------------------------------------------


@router.get("/api/users")
async def list_users(request: Request,
                     _session: SessionContext = Depends(require_system_admin)) -> Any:
    return JSONResponse({"ok": True, "users": registry.list_users(_data_root(request))})


@router.post("/api/users")
async def create_user(request: Request,
                      session: SessionContext = Depends(require_system_admin)) -> Any:
    body = await json_body(request)
    data_root = _data_root(request)
    role = str(body.get("role") or "user")
    result = registry.create_user(data_root, str(body.get("name") or ""), role,
                                  password=str(body.get("password") or ""))
    space = result.get("space")
    if space:
        space_dir = storage.ensure_space_dir(space, data_root, registry.all_spaces(data_root))
        storage.ensure_member_dir(space_dir, result["user"]["id"])
    registry.audit(data_root, actor_kind="admin_session", actor_user_id=session.user_id,
                   action="user.create", target=result["user"]["id"],
                   detail={"role": role})
    return JSONResponse(result)


@router.patch("/api/users/{user_id}")
async def patch_user(request: Request, user_id: str,
                     session: SessionContext = Depends(require_system_admin)) -> Any:
    body = await json_body(request)
    data_root = _data_root(request)
    if "status" in body or "disabled" in body:
        status = str(body.get("status") or ("disabled" if body.get("disabled") else "active"))
        registry.set_user_status(data_root, user_id, status, actor_user_id=session.user_id)
    if "role" in body:
        registry.set_user_role(data_root, user_id, str(body.get("role")),
                               actor_user_id=session.user_id)
    return JSONResponse({"ok": True, "user": registry.get_user(data_root, user_id)})


@router.post("/api/users/{user_id}/password")
async def set_user_password(request: Request, user_id: str,
                            session: SessionContext = Depends(require_system_admin)) -> Any:
    body = await json_body(request)
    return result_response(registry.change_password(_data_root(request), user_id,
                                                    str(body.get("password") or ""),
                                                    actor_user_id=session.user_id))


@router.delete("/api/users/{user_id}")
async def delete_user(request: Request, user_id: str,
                      session: SessionContext = Depends(require_system_admin)) -> Any:
    return result_response(registry.delete_user(_data_root(request), user_id,
                                                actor_user_id=session.user_id))


# ---------------------------------------------------------------------------
# 当前账号
# ---------------------------------------------------------------------------


@router.get("/api/me")
async def me(request: Request, session: SessionContext = Depends(require_session)) -> Any:
    from routers.me import me as me_handler
    return await me_handler(request, session)


# ---------------------------------------------------------------------------
# 系统配置 / 模型
# ---------------------------------------------------------------------------


@router.get("/api/embedding")
async def embedding_status(request: Request,
                           _session: SessionContext = Depends(require_system_admin)) -> Any:
    return JSONResponse(_embedding_view(_config(request)))


@router.post("/api/embedding/download")
async def embedding_download(request: Request,
                             _session: SessionContext = Depends(require_system_admin)) -> Any:
    body = await json_body(request)
    config = _config(request)
    model = local_embed.get_model(str(body.get("id") or ""))
    if model is None:
        raise invalid_argument(f"未知模型：{body.get('id')}")
    root = local_embed.model_root(config.get("embedding") or {}, config["data_dir"])
    if not root:
        raise invalid_argument("未配置本地模型目录")
    if local_embed.installed(model, root):
        return JSONResponse({"ok": True, "message": "模型已下载", "models": _embedding_view(config)["models"]})
    state = _download_state(model["id"])
    if state and state.get("state") == "downloading":
        return JSONResponse({"ok": True, "message": "下载已在进行"})
    _start_download(model, root, str(body.get("mirror") or "").strip() or None)
    return JSONResponse({"ok": True, "message": f"开始下载 {model['name']}"})


@router.post("/api/embedding/remove")
async def embedding_remove(request: Request,
                           _session: SessionContext = Depends(require_system_admin)) -> Any:
    body = await json_body(request)
    config = _config(request)
    model = local_embed.get_model(str(body.get("id") or ""))
    if model is None:
        raise invalid_argument(f"未知模型：{body.get('id')}")
    root = local_embed.model_root(config.get("embedding") or {}, config["data_dir"])
    local_embed.remove(model, root)
    _set_download(model["id"], state="idle", done=0, total=0, message="")
    return JSONResponse({"ok": True, "message": f"已删除 {model['name']}"})


@router.post("/api/config/probe")
async def config_probe(request: Request,
                       _session: SessionContext = Depends(require_system_admin)) -> Any:
    body = await json_body(request)
    kind = str(body.get("kind") or "").strip()
    if kind not in {"embedding", "llm", "agent", "storage"}:
        raise invalid_argument(f"未知检测类型：{kind}")
    return JSONResponse(setup.probe(kind, body, _config(request)))


@router.get("/api/config")
async def read_config(request: Request,
                      _session: SessionContext = Depends(require_system_admin)) -> Any:
    return JSONResponse(setup.status(_config(request)))


@router.post("/api/config")
async def apply_config(request: Request,
                       session: SessionContext = Depends(require_system_admin)) -> Any:
    body = await json_body(request)
    if isinstance(body.get("trash"), dict):
        trash = body["trash"]
        if trash.get("enabled", True):
            storage.validate_trash_path(_data_root(request), str(trash.get("path") or "trash"))
    old = _config(request)
    result = setup.apply_setup(old, body)
    if result.get("ok"):
        request.app.state.config = config_module.resolve_config(argparse.Namespace(
            config=old.get("config_path"), data_dir=old.get("data_dir"),
            host=None, port=None))
        registry.audit(_data_root(request), actor_kind="admin_session",
                       actor_user_id=session.user_id, action="system.config.update")
    return JSONResponse(result)


@router.post("/api/restart")
async def restart(request: Request,
                  _session: SessionContext = Depends(require_system_admin)) -> Any:
    _restart(request)
    return JSONResponse({"ok": True, "message": "服务正在重启…"})


# ---------------------------------------------------------------------------
# 健康 / 统计 / 审计
# ---------------------------------------------------------------------------


@router.get("/api/health")
async def admin_health(request: Request,
                       _session: SessionContext = Depends(require_system_admin)) -> Any:
    config = _config(request)
    data_root = config["data_dir"]
    try:
        counts = registry.stats(data_root)
        ok, error = True, None
    except Exception as exc:  # noqa: BLE001
        counts, ok, error = {}, False, str(exc)
    return JSONResponse({"ok": ok, "version": VERSION, "dataDir": data_root,
                         "configPath": config.get("config_path"), "counts": counts,
                         "capture": {"lines": 0, "files": 0}, "error": error})


@router.get("/api/stats")
async def admin_stats(request: Request,
                      _session: SessionContext = Depends(require_system_admin)) -> Any:
    data_root = _data_root(request)
    return JSONResponse({"ok": True, "dataDir": data_root, "counts": registry.stats(data_root)})


@router.get("/api/audit")
async def admin_audit(request: Request, limit: int = 100, spaceId: str | None = None,
                      _session: SessionContext = Depends(require_system_admin)) -> Any:
    return JSONResponse({"ok": True,
                         "events": registry.list_audit(_data_root(request), limit=limit,
                                                       space_id=spaceId)})


# ---------------------------------------------------------------------------
# 运行观测：LLM 请求 / 嵌入处理 / 队列（系统管理员）
# ---------------------------------------------------------------------------


def _downloads_snapshot() -> list[dict[str, Any]]:
    with _DOWNLOAD_LOCK:
        return [{"modelId": model_id, **state}
                for model_id, state in sorted(_DOWNLOADS.items())]


@router.get("/api/observability/summary")
async def observability_summary(request: Request, hours: int = 24,
                                _session: SessionContext = Depends(require_system_admin)) -> Any:
    return JSONResponse({"ok": True, **observability.summary(_data_root(request), hours=hours)})


@router.get("/api/observability/llm")
async def observability_llm(request: Request, limit: int = 100, offset: int = 0,
                            status: str | None = None, scope: str | None = None,
                            spaceId: str | None = None,
                            _session: SessionContext = Depends(require_system_admin)) -> Any:
    calls = observability.list_llm_calls(_data_root(request), limit=limit, offset=offset,
                                         status=status, scope=scope, space_id=spaceId)
    return JSONResponse({"ok": True, "calls": calls})


@router.get("/api/observability/embed")
async def observability_embed(request: Request, limit: int = 100, offset: int = 0,
                              status: str | None = None, scope: str | None = None,
                              spaceId: str | None = None,
                              _session: SessionContext = Depends(require_system_admin)) -> Any:
    calls = observability.list_embed_calls(_data_root(request), limit=limit, offset=offset,
                                           status=status, scope=scope, space_id=spaceId)
    return JSONResponse({"ok": True, "calls": calls})


@router.get("/api/observability/queues")
async def observability_queues(request: Request,
                               _session: SessionContext = Depends(require_system_admin)) -> Any:
    snapshot = observability.queue_snapshot(_config(request))
    snapshot["downloads"] = _downloads_snapshot()
    return JSONResponse({"ok": True, **snapshot})


# ---------------------------------------------------------------------------
# 记忆（当前空间，session）
# ---------------------------------------------------------------------------


@router.get("/api/current-space")
async def current_space(request: Request,
                        session: SessionContext = Depends(require_session)) -> Any:
    data_root = _data_root(request)
    requested = extract_space_id(request)
    if requested:
        identity = resolve_space_scope(request, requested)
    else:
        spaces = registry.list_spaces(data_root, user_id=session.user_id,
                                      view="mine" if session.role != "admin" else "all")
        active = [space for space in spaces if space.get("status") != "trashed"]
        if not active:
            return JSONResponse({"ok": False, "error": "space_not_found",
                                 "message": "当前没有可用的空间"}, status_code=404)
        identity = resolve_space_scope(request, active[0]["id"])
    return JSONResponse({"ok": True, "space": identity.public_view(),
                         "spaceId": identity.space_id,
                         "spaceDir": identity.space_dir})


@router.post("/api/memory/search")
async def admin_memory_search(request: Request,
                              ctx: access.SpaceIdentity = Depends(resolve_admin_space)) -> Any:
    libraries = access.libraries(ctx.space_dir, ctx)
    result = search_store.search(ctx.space_dir, await json_body(request),
                                 _effective(request, ctx).get("embedding") or {},
                                 libraries=libraries,
                                 vectors_path=_vectors_path(request, ctx.space_id))
    result["spaceId"] = ctx.space_id
    return result_response(result)


@router.post("/api/memory/list")
async def admin_memory_list(request: Request,
                            ctx: access.SpaceIdentity = Depends(resolve_admin_space)) -> Any:
    libraries = access.libraries(ctx.space_dir, ctx)
    result = memory_store.list_entries(ctx.space_dir, await json_body(request), libraries)
    result["spaceId"] = ctx.space_id
    return result_response(result)


@router.post("/api/memory/read")
async def admin_memory_read(request: Request,
                            ctx: access.SpaceIdentity = Depends(resolve_admin_space)) -> Any:
    body = await json_body(request)
    uri = str(body.get("uri") or "")
    try:
        entry = access.get_visible_entry(ctx.space_dir, ctx, uri, "read")
    except ApiError as error:
        return result_response(error.payload())
    return result_response({
        "ok": True, "spaceId": ctx.space_id,
        "uri": entry["uri"], "type": entry["type"], "title": entry["title"],
        "tags": entry["tags"], "created": entry["created"], "updated": entry["updated"],
        "source": entry["source"], "confidence": entry["confidence"],
        "links": entry["links"], "content": entry["body"],
        "layer": entry.get("layer"), "author": entry.get("author"),
        "authorName": entry.get("authorName"),
        "readOnly": not access.can_write_entry(ctx, entry),
        "canDelete": access.can_delete_entry(ctx, entry),
        "canShare": access.can_share_entry(ctx, entry),
    })


@router.post("/api/memory/edit")
async def admin_memory_edit(request: Request,
                            ctx: access.SpaceIdentity = Depends(resolve_admin_space)) -> Any:
    body = await json_body(request)
    uri = str(body.get("uri") or "")
    access.get_visible_entry(ctx.space_dir, ctx, uri, "edit")
    result = memory_store.edit_entry(ctx.space_dir, body)
    if result.get("ok"):
        result["spaceId"] = ctx.space_id
    return result_response(result)


@router.post("/api/memory/forget")
async def admin_memory_forget(request: Request,
                              ctx: access.SpaceIdentity = Depends(resolve_admin_space)) -> Any:
    body = await json_body(request)
    if body.get("confirm") is not True:
        return result_response({"ok": False, "message": "删除必须显式传 confirm: true。"})
    uri = str(body.get("uri") or "")
    entry = access.get_visible_entry(ctx.space_dir, ctx, uri, "delete")
    if entry["layer"] == memory_store.LAYER_SELF and entry["author"] != ctx.user_id:
        reason = str(body.get("reason") or "").strip()
        if not reason:
            raise invalid_argument("代删他人个人层记忆必须填写原因（reason）")
    result = memory_store.forget_entry(ctx.space_dir, body)
    if result.get("ok"):
        registry.audit(_data_root(request), actor_kind="admin_session",
                       actor_user_id=ctx.user_id, space_id=ctx.space_id,
                       action="memory.forget", target=uri,
                       detail={"author": entry.get("author"),
                               "reason": str(body.get("reason") or "")})
        result["spaceId"] = ctx.space_id
    return result_response(result)


@router.post("/api/memory/share")
async def admin_memory_share(request: Request,
                             ctx: access.SpaceIdentity = Depends(resolve_admin_space)) -> Any:
    body = await json_body(request)
    uri = str(body.get("uri") or "")
    access.get_visible_entry(ctx.space_dir, ctx, uri, "share")
    result = memory_store.share_entry(ctx.space_dir, uri, shared_by=ctx.user_id,
                                      shared_by_name=ctx.user_name)
    if result.get("ok"):
        result["spaceId"] = ctx.space_id
    return result_response(result)


@router.post("/api/memory/overview")
async def admin_memory_overview(request: Request,
                                ctx: access.SpaceIdentity = Depends(resolve_admin_space)) -> Any:
    libraries = access.libraries(ctx.space_dir, ctx)
    entries = memory_store.scan_entries(ctx.space_dir, libraries)
    return result_response({"ok": True, "spaceId": ctx.space_id,
                            "content": memory_store.overview_text(entries)})


@router.post("/api/memory/tree")
async def admin_memory_tree(request: Request,
                            ctx: access.SpaceIdentity = Depends(resolve_admin_space)) -> Any:
    libraries = access.libraries(ctx.space_dir, ctx)
    return result_response({"ok": True, "spaceId": ctx.space_id,
                            "files": memory_store.walk_tree(ctx.space_dir, libraries)})


@router.post("/api/memory/reflect")
async def admin_memory_reflect(request: Request,
                             ctx: access.SpaceIdentity = Depends(resolve_admin_space)) -> Any:
    libraries = access.libraries(ctx.space_dir, ctx)
    result = agent.memory_reflect(ctx.space_dir, await json_body(request),
                                _effective(request, ctx), libraries,
                                _vectors_path(request, ctx.space_id))
    result["spaceId"] = ctx.space_id
    return result_response(result)


@router.post("/api/decision/solve")
async def admin_decision_solve(request: Request,
                               ctx: access.SpaceIdentity = Depends(resolve_admin_space)) -> Any:
    libraries = access.libraries(ctx.space_dir, ctx)
    body = await json_body(request)
    layer = access.write_layer(ctx, body.get("layer"))
    result = agent.decide(ctx.space_dir, body, _effective(request, ctx), libraries,
                          _vectors_path(request, ctx.space_id), layer=layer,
                          author=ctx.user_id, author_name=ctx.user_name)
    result["spaceId"] = ctx.space_id
    return result_response(result)


@router.get("/api/summary")
async def admin_summary(request: Request,
                        _session: SessionContext = Depends(require_system_admin)) -> Any:
    return await admin_health(request, _session)


@router.get("/page")
async def admin_page(request: Request) -> Response:
    return RedirectResponse("/admin", status_code=302)
