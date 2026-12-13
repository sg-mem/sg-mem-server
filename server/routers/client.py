"""client API：DSH 插件 / CLI / MCP 客户端使用，require_client 鉴权。

凭证是用户 API key，绑定的空间决定读写位置；空间来自请求头 / URL，单关联 key 可省略。
响应统一带 ``spaceId``，便于客户端断言写到了哪个空间。
"""

from __future__ import annotations

import os
from typing import Any

from fastapi import APIRouter, Depends, Request

import access
import agent
import capture
import memory_store
import providers
import registry
import scope
import search_store
import soul
from auth import require_client
from http_utils import json_body, result_response

VERSION = "0.6.0"

router = APIRouter(prefix="/api/v1", tags=["client"])


def _vectors_path(request: Request, space_id: str) -> str:
    data_root = request.app.state.config["data_dir"]
    return os.path.join(data_root, "state", "vectors", f"{space_id}.json")


def _effective(request: Request, ctx: access.SpaceIdentity) -> dict[str, Any]:
    return providers.config_for_space(ctx.space or {}, request.app.state.config)


def _entry_payload(entry: dict[str, Any]) -> dict[str, Any]:
    return {
        "ok": True,
        "uri": entry["uri"], "type": entry["type"], "title": entry["title"],
        "tags": entry["tags"], "created": entry["created"], "updated": entry["updated"],
        "source": entry["source"], "confidence": entry["confidence"],
        "links": entry["links"], "content": entry["body"],
        "layer": entry.get("layer"), "author": entry.get("author"),
        "authorName": entry.get("authorName"),
        "copiedFrom": entry.get("copiedFrom"), "derived": entry.get("derived"),
        "reviewStatus": entry.get("reviewStatus"),
        "server": entry.get("server"), "pwd": entry.get("pwd"),
        "projectId": entry.get("projectId"),
    }


@router.get("/spaces")
async def list_spaces(request: Request, ctx=Depends(require_client)) -> Any:
    data_root = request.app.state.config["data_dir"]
    rows = []
    for space_id, permission in (ctx.grants or {}).items():
        space = registry.get_space(data_root, space_id)
        if space is None or space.get("status") == "trashed":
            continue
        member = registry.member_of(data_root, space_id, ctx.user_id)
        rows.append({
            "id": space_id,
            "name": space["name"],
            "permission": permission,
            "role": member["role"] if member else None,
            "memoryAccess": "all" if (member and member["role"] in registry.ADMIN_ROLES) else (member or {}).get("memoryAccess"),
            "isCurrent": space_id == ctx.space_id,
        })
    return {"ok": True, "spaces": rows}


@router.get("/space")
async def current_space(ctx=Depends(require_client)) -> Any:
    return {"ok": True, "space": ctx.public_view(), "spaceId": ctx.space_id}


@router.post("/scope")
async def resolve_scope(request: Request, ctx=Depends(require_client)) -> Any:
    """解析请求体的作用域并回显（不读记忆、不写盘）。

    客户端用它显示"这条记忆会落在哪个项目/机器、是怎么算出来的"：
    `project_id` 留空时按 `project_hint` 推导（与 recall/write/capture 同一份规则）。
    """
    info = scope.from_payload(await json_body(request))
    return result_response({"ok": True, "scope": info, "spaceId": ctx.space_id})


@router.post("/memory/write")
async def memory_write(request: Request, ctx=Depends(require_client)) -> Any:
    access.require_write(ctx)
    body = await json_body(request)
    layer = access.write_layer(ctx, body.get("layer"))
    author = ctx.user_id
    result = memory_store.write_entry(ctx.space_dir, body, layer=layer, author=author,
                                      author_name=ctx.user_name)
    if result.get("ok"):
        result["spaceId"] = ctx.space_id
    return result_response(result)


@router.post("/memory/read")
async def memory_read(request: Request, ctx=Depends(require_client)) -> Any:
    body = await json_body(request)
    uri = str(body.get("uri") or "")
    try:
        entry = access.get_visible_entry(ctx.space_dir, ctx, uri, "read")
    except Exception as error:  # noqa: BLE001 - 统一错误信封
        from errors import ApiError
        if isinstance(error, ApiError):
            return result_response({"ok": False, "error": error.code, "message": error.message})
        raise
    payload = _entry_payload(entry)
    payload["readOnly"] = not access.can_write_entry(ctx, entry)
    payload["spaceId"] = ctx.space_id
    return result_response(payload)


@router.post("/memory/edit")
async def memory_edit(request: Request, ctx=Depends(require_client)) -> Any:
    access.require_write(ctx)
    body = await json_body(request)
    uri = str(body.get("uri") or "")
    access.get_visible_entry(ctx.space_dir, ctx, uri, "edit")
    result = memory_store.edit_entry(ctx.space_dir, body)
    if result.get("ok"):
        result["spaceId"] = ctx.space_id
    return result_response(result)


@router.post("/memory/search")
async def memory_search(request: Request, ctx=Depends(require_client)) -> Any:
    body = await json_body(request)
    libraries = access.libraries(ctx.space_dir, ctx)
    result = search_store.search(ctx.space_dir, body,
                                 _effective(request, ctx).get("embedding") or {},
                                 libraries=libraries,
                                 vectors_path=_vectors_path(request, ctx.space_id))
    if result.get("ok"):
        result["spaceId"] = ctx.space_id
    return result_response(result)


@router.post("/memory/list")
async def memory_list(request: Request, ctx=Depends(require_client)) -> Any:
    libraries = access.libraries(ctx.space_dir, ctx)
    result = memory_store.list_entries(ctx.space_dir, await json_body(request), libraries)
    result["spaceId"] = ctx.space_id
    return result_response(result)


@router.post("/memory/forget")
async def memory_forget(request: Request, ctx=Depends(require_client)) -> Any:
    access.require_write(ctx)
    body = await json_body(request)
    if body.get("confirm") is not True:
        return result_response({"ok": False, "message": "删除必须显式传 confirm: true。"})
    entry = access.get_visible_entry(ctx.space_dir, ctx, str(body.get("uri") or ""), "delete")
    if entry["layer"] == memory_store.LAYER_SELF and entry["author"] != ctx.user_id:
        return result_response({"ok": False, "message": "key 不能代删他人个人层记忆；请用后台会话"})
    result = memory_store.forget_entry(ctx.space_dir, body)
    if result.get("ok"):
        result["spaceId"] = ctx.space_id
        registry.audit(request.app.state.config["data_dir"], actor_kind="api_key",
                       actor_user_id=ctx.user_id, api_key_id=ctx.key_id,
                       space_id=ctx.space_id, action="memory.forget",
                       target=entry["uri"])
    return result_response(result)


@router.post("/memory/overview")
async def memory_overview(request: Request, ctx=Depends(require_client)) -> Any:
    libraries = access.libraries(ctx.space_dir, ctx)
    entries = memory_store.scan_entries(ctx.space_dir, libraries)
    return result_response({"ok": True, "spaceId": ctx.space_id,
                            "content": memory_store.overview_text(entries)})


@router.post("/memory/share")
async def memory_share(request: Request, ctx=Depends(require_client)) -> Any:
    access.require_write(ctx)
    body = await json_body(request)
    uri = str(body.get("uri") or "")
    entry = access.get_visible_entry(ctx.space_dir, ctx, uri, "share")
    result = memory_store.share_entry(ctx.space_dir, uri, shared_by=ctx.user_id,
                                      shared_by_name=ctx.user_name)
    if result.get("ok"):
        result["spaceId"] = ctx.space_id
        registry.audit(request.app.state.config["data_dir"], actor_kind="api_key",
                       actor_user_id=ctx.user_id, api_key_id=ctx.key_id,
                       space_id=ctx.space_id, action="memory.share",
                       target=uri, detail={"copy": result.get("uri")})
    return result_response(result)


@router.post("/memory/reflect")
async def memory_reflect(request: Request, ctx=Depends(require_client)) -> Any:
    libraries = access.libraries(ctx.space_dir, ctx)
    result = agent.memory_reflect(ctx.space_dir, await json_body(request),
                                _effective(request, ctx), libraries,
                                _vectors_path(request, ctx.space_id))
    result["spaceId"] = ctx.space_id
    return result_response(result)


@router.post("/memory/recall")
async def memory_recall(request: Request, ctx=Depends(require_client)) -> Any:
    """会话开始召回：记忆片段 + 人物画像（soul）；不调 LLM。"""
    body = await json_body(request)
    if scope.normalize_mode(body.get("scopeMode")) is None:
        return result_response({"ok": False,
                                "message": f"scopeMode 只能是 {' / '.join(scope.SCOPE_MODES)}"})
    soul_layer = str(body.get("soulLayer") or "self")
    if soul_layer not in soul.LAYERS:
        return result_response({"ok": False, "message": "soulLayer 只能是 self 或 space"})
    libraries = access.libraries(ctx.space_dir, ctx)
    result = search_store.recall(ctx.space_dir, body,
                                 _effective(request, ctx).get("embedding") or {},
                                 libraries=libraries,
                                 vectors_path=_vectors_path(request, ctx.space_id))
    result["soul"] = (soul.read_soul(ctx.space_dir, soul_layer, ctx.user_id)
                      if body.get("includeSoul") is not False else None)
    result["spaceId"] = ctx.space_id
    return result_response(result)


@router.post("/memory/soul")
async def memory_soul_read(request: Request, ctx=Depends(require_client)) -> Any:
    """读人物画像；与记忆条目分开，不参与检索。"""
    body = await json_body(request)
    layer = str(body.get("layer") or "self")
    if layer not in soul.LAYERS:
        return result_response({"ok": False, "message": "layer 只能是 self 或 space"})
    return result_response({"ok": True, "soul": soul.read_soul(ctx.space_dir, layer, ctx.user_id),
                            "spaceId": ctx.space_id})


@router.post("/memory/soul/write")
async def memory_soul_write(request: Request, ctx=Depends(require_client)) -> Any:
    """提交画像信息：服务器 agent 合并进 SOUL.md（一次请求完成，不落队列）。"""
    access.require_write(ctx)
    body = await json_body(request)
    layer = access.write_layer(ctx, body.get("layer"))
    result = agent.merge_soul(ctx.space_dir, layer, ctx.user_id, body.get("content"),
                              _effective(request, ctx))
    if result.get("ok"):
        result["spaceId"] = ctx.space_id
        registry.audit(request.app.state.config["data_dir"], actor_kind="api_key",
                       actor_user_id=ctx.user_id, api_key_id=ctx.key_id,
                       space_id=ctx.space_id, action="soul.update",
                       target=f"{layer}/SOUL.md",
                       detail={"charCount": result.get("charCount"),
                               "model": result.get("model")})
    return result_response(result)


@router.post("/decision/solve")
async def decision_solve(request: Request, ctx=Depends(require_client)) -> Any:
    """服务器端决策：检索记忆 + LLM 选择，只返回结论，不落库。"""
    body = await json_body(request)
    libraries = access.libraries(ctx.space_dir, ctx)
    result = agent.decide(ctx.space_dir, body, _effective(request, ctx), libraries,
                          _vectors_path(request, ctx.space_id), record=False,
                          author=ctx.user_id, author_name=ctx.user_name)
    result["spaceId"] = ctx.space_id
    return result_response(result)


@router.post("/capture")
async def capture_endpoint(request: Request, ctx=Depends(require_client)) -> Any:
    access.require_write(ctx)
    body = await json_body(request)
    effective = _effective(request, ctx)
    result = capture.store_capture(ctx.space_dir, ctx.user_id, body,
                                   effective.get("capture") or {}, effective.get("llm") or {},
                                   author_name=ctx.user_name)
    result["spaceId"] = ctx.space_id
    return result_response(result)
