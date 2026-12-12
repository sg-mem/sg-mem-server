"""后台空间 API：空间、成员、存储、规则、统计、回收站。"""

from __future__ import annotations

import os
import shutil
from typing import Any

from fastapi import APIRouter, Depends, Request

import access
import agent
import distill
import memory_store
import providers
import registry
import settings as space_settings
import soul
import storage
from auth import (SessionContext, require_session, require_system_admin,
                  resolve_space_scope)
from errors import ApiError, forbidden, invalid_argument, not_found
from http_utils import json_body, result_response

router = APIRouter(prefix="/admin/api", tags=["admin"])


def _config(request: Request) -> dict[str, Any]:
    return request.app.state.config


def _data_root(request: Request) -> str:
    return str(request.app.state.config["data_dir"])


def _manager(identity: access.SpaceIdentity) -> None:
    if not identity.is_manager:
        raise forbidden("需要空间 owner/admin 权限")


def _owner_or_system(identity: access.SpaceIdentity) -> None:
    if not (identity.role == "owner" or identity.is_system_admin):
        raise forbidden("需要空间 owner 权限")


def _space_view(request: Request, identity: access.SpaceIdentity, *,
                with_stats: bool = False) -> dict[str, Any]:
    space = identity.space or {}
    view = {
        "id": space.get("id"),
        "name": space.get("name"),
        "ownerUserId": space.get("ownerUserId"),
        "status": space.get("status"),
        "storageMode": space.get("storageMode"),
        "storagePath": space.get("storagePath"),
        "settings": space_settings.resolve_space_settings(space, _config(request)),
        "providerPolicy": space.get("providerPolicy") or {},
        "createdAt": space.get("createdAt"),
        "updatedAt": space.get("updatedAt"),
        "role": identity.role,
        "memoryAccess": identity.memory_access,
        "canWrite": identity.can_write,
        "canManage": identity.is_manager,
        "spaceDir": identity.space_dir,
    }
    if with_stats:
        libraries = access.libraries(identity.space_dir, identity)
        stats = memory_store.space_stats(identity.space_dir, libraries)
        stats.update(storage.directory_stats(identity.space_dir))
        from capture import count_captures
        stats["captures"] = count_captures(identity.space_dir,
                                           access.visible_user_ids(identity.space_dir, identity))
        view["stats"] = stats
        view["members"] = len(registry.list_members(_data_root(request), space.get("id")))
    return view


@router.get("/spaces")
async def list_spaces(request: Request, view: str = "mine", status: str | None = None,
                      q: str | None = None,
                      session: SessionContext = Depends(require_session)) -> Any:
    data_root = _data_root(request)
    effective = "all" if (view == "all" and session.role == "admin") else "mine"
    rows = registry.list_spaces(data_root, user_id=session.user_id, view=effective,
                                status=status, q=q)
    result = []
    for space in rows:
        item = dict(space)
        member = registry.member_of(data_root, space["id"], session.user_id)
        item["role"] = "owner" if session.role == "admin" else (member or {}).get("role")
        item["memoryAccess"] = ("all" if (session.role == "admin" or item["role"] in registry.ADMIN_ROLES)
                                else (member or {}).get("memoryAccess"))
        result.append(item)
    return {"ok": True, "view": effective, "spaces": result}


@router.post("/spaces")
async def create_space(request: Request, session: SessionContext = Depends(require_session)) -> Any:
    data_root = _data_root(request)
    body = await json_body(request)
    name = str(body.get("name") or "").strip()
    owner_id = str(body.get("ownerUserId") or session.user_id)
    if owner_id != session.user_id and session.role != "admin":
        raise forbidden("只有系统管理员能代别人建空间")
    max_per_user = int((_config(request).get("spaces") or {}).get("maxPerUser") or 0)
    settings_body = body.get("settings")
    validated = space_settings.validate_space_settings(settings_body) if settings_body else None
    space = registry.create_space(data_root, owner_id, name, settings=validated,
                                  max_per_user=max_per_user, actor_user_id=session.user_id)
    storage.ensure_space_dir(space, data_root, registry.all_spaces(data_root))
    storage.ensure_member_dir(storage.resolve_space_dir(space, data_root), owner_id)
    identity = resolve_space_scope(request, space["id"])
    return {"ok": True, "space": _space_view(request, identity)}


@router.get("/spaces/{space_id}")
async def get_space(request: Request, space_id: str,
                    session: SessionContext = Depends(require_session)) -> Any:
    identity = resolve_space_scope(request, space_id)
    return {"ok": True, "space": _space_view(request, identity, with_stats=True)}


@router.patch("/spaces/{space_id}")
async def patch_space(request: Request, space_id: str,
                      session: SessionContext = Depends(require_session)) -> Any:
    identity = resolve_space_scope(request, space_id)
    _manager(identity)
    body = await json_body(request)
    data_root = _data_root(request)
    if body.get("storagePath") is not None or body.get("storageMode") is not None:
        raise forbidden("存储位置只能通过系统管理员的「迁移存储」修改")
    updates: dict[str, Any] = {}
    if "name" in body:
        updates["name"] = str(body.get("name") or "")
    if "settings" in body:
        current = space_settings.resolve_space_settings(identity.space or {}, _config(request))
        merged = space_settings.merge_space_settings(current, body.get("settings") or {})
        updates["settings"] = merged
    if "status" in body:
        if session.role != "admin" and body.get("status") != "archived":
            raise forbidden("只有系统管理员能恢复/归档为其他状态")
        updates["status"] = str(body.get("status"))
    if not updates:
        raise invalid_argument("没有可更新的字段（name/settings/status）")
    registry.update_space(data_root, space_id, actor_user_id=session.user_id, **updates)
    updated = registry.get_space(data_root, space_id) or {}
    identity = resolve_space_scope(request, space_id)
    identity.space = updated
    return {"ok": True, "space": _space_view(request, identity)}


@router.delete("/spaces/{space_id}")
async def delete_space(request: Request, space_id: str,
                       session: SessionContext = Depends(require_session)) -> Any:
    identity = resolve_space_scope(request, space_id)
    _owner_or_system(identity)
    body = await json_body(request, allow_empty=True)
    if str(body.get("confirm") or "") not in {identity.space.get("name") or "", "DELETE"}:
        raise invalid_argument("删除空间需要二次确认：confirm 传空间名或 DELETE")
    data_root = _data_root(request)
    config = _config(request)
    trash = storage.trash_config(config)
    if not trash["enabled"]:
        raise ApiError("trash_disabled", "回收站未启用，当前版本不允许直接物理删除空间")
    moved = storage.move_to_trash(identity.space or {}, data_root, config)
    registry.mark_trashed(data_root, space_id, from_path=moved["from"], to_path=moved["to"],
                          actor_user_id=session.user_id)
    return {"ok": True, "id": space_id, "trashedTo": moved["to"]}


# ---- 成员 ----


@router.get("/spaces/{space_id}/members")
async def list_members(request: Request, space_id: str,
                       session: SessionContext = Depends(require_session)) -> Any:
    resolve_space_scope(request, space_id)
    return {"ok": True, "members": registry.list_members(_data_root(request), space_id)}


@router.post("/spaces/{space_id}/members")
async def add_member(request: Request, space_id: str,
                     session: SessionContext = Depends(require_session)) -> Any:
    identity = resolve_space_scope(request, space_id)
    _manager(identity)
    body = await json_body(request)
    data_root = _data_root(request)
    user_id = str(body.get("userId") or "").strip()
    if not user_id:
        name = str(body.get("name") or "").strip()
        user = registry.get_user_by_name(data_root, name) if name else None
        if user is None:
            raise not_found("按 userId 或 name 指定一个已存在用户")
        user_id = user["id"]
    role = str(body.get("role") or "writer")
    memory_access = body.get("memoryAccess")
    result = registry.add_member(data_root, space_id, user_id, role=role,
                                 memory_access=memory_access, invited_by=session.user_id)
    storage.ensure_member_dir(identity.space_dir, user_id)
    return {"ok": True, "member": result}


@router.patch("/spaces/{space_id}/members/{user_id}")
async def patch_member(request: Request, space_id: str, user_id: str,
                       session: SessionContext = Depends(require_session)) -> Any:
    identity = resolve_space_scope(request, space_id)
    _manager(identity)
    body = await json_body(request)
    result = registry.update_member(
        _data_root(request), space_id, user_id,
        role=body.get("role"), memory_access=body.get("memoryAccess"),
        actor_user_id=session.user_id)
    return {"ok": True, "member": result}


@router.delete("/spaces/{space_id}/members/{user_id}")
async def remove_member(request: Request, space_id: str, user_id: str,
                        session: SessionContext = Depends(require_session)) -> Any:
    identity = resolve_space_scope(request, space_id)
    _manager(identity)
    return registry.remove_member(_data_root(request), space_id, user_id,
                                  actor_user_id=session.user_id)


@router.post("/spaces/{space_id}/transfer")
async def transfer_owner(request: Request, space_id: str,
                         session: SessionContext = Depends(require_session)) -> Any:
    identity = resolve_space_scope(request, space_id)
    _owner_or_system(identity)
    body = await json_body(request)
    new_owner = str(body.get("userId") or "").strip()
    if not new_owner:
        raise invalid_argument("userId 不能为空")
    return registry.transfer_owner(_data_root(request), space_id, new_owner,
                                   actor_user_id=session.user_id)


# ---- 模型服务商（空间可用策略 / 当前选择） ----


def _provider_state(request: Request, identity: access.SpaceIdentity) -> dict[str, Any]:
    system_cfg = _config(request)
    providers_cfg = system_cfg.get("providers") if isinstance(system_cfg.get("providers"), dict) else {
        "embedding": [], "llm": []}
    defaults = system_cfg.get("providerDefaults") if isinstance(system_cfg.get("providerDefaults"), dict) else {}
    space = identity.space or {}
    available: dict[str, list[dict[str, Any]]] = {}
    all_providers: dict[str, list[dict[str, Any]]] = {}
    active: dict[str, str] = {}
    for kind in ("embedding", "llm"):
        chosen, items, active_id = providers.active_for_space(kind, providers_cfg, defaults, space)
        available[kind] = [providers.public_view(item) for item in items]
        all_providers[kind] = [providers.public_view(item) for item in providers_cfg.get(kind) or []
                               if item.get("enabled", True)]
        active[kind] = active_id
    return {"available": available, "all": all_providers, "active": active,
            "policy": space.get("providerPolicy") or {},
            "defaults": defaults}


@router.get("/spaces/{space_id}/providers")
async def get_space_providers(request: Request, space_id: str,
                              session: SessionContext = Depends(require_session)) -> Any:
    identity = resolve_space_scope(request, space_id)
    state = _provider_state(request, identity)
    return {"ok": True, **state,
            "canManagePolicy": identity.is_system_admin,
            "canSelect": identity.is_manager}


@router.put("/spaces/{space_id}/providers/policy")
async def put_provider_policy(request: Request, space_id: str,
                              session: SessionContext = Depends(require_system_admin)) -> Any:
    identity = resolve_space_scope(request, space_id)
    body = await json_body(request)
    system_cfg = _config(request)
    providers_cfg = system_cfg.get("providers") if isinstance(system_cfg.get("providers"), dict) else {
        "embedding": [], "llm": []}
    policy: dict[str, list[str]] = {}
    for kind in ("embedding", "llm"):
        raw = body.get(kind)
        if raw is None:
            policy[kind] = []
            continue
        if not isinstance(raw, list):
            raise invalid_argument(f"{kind} 必须是服务商 id 数组")
        known = {str(item.get("id")) for item in providers_cfg.get(kind) or []}
        unknown = [str(item) for item in raw if str(item) not in known]
        if unknown:
            raise invalid_argument(f"未知 {kind} 服务商：{', '.join(unknown)}")
        policy[kind] = [str(item) for item in raw]
    registry.update_space(_data_root(request), space_id, provider_policy=policy,
                          actor_user_id=session.user_id,
                          action="space.providers.policy")
    identity.space["providerPolicy"] = policy
    state = _provider_state(request, identity)
    return {"ok": True, **state}


@router.patch("/spaces/{space_id}/providers/active")
async def patch_provider_active(request: Request, space_id: str,
                                session: SessionContext = Depends(require_session)) -> Any:
    identity = resolve_space_scope(request, space_id)
    _manager(identity)
    body = await json_body(request)
    state = _provider_state(request, identity)
    current = space_settings.resolve_space_settings(identity.space or {}, _config(request))
    selection = dict((current.get("providers") or {}))
    for kind in ("embedding", "llm", "agent"):
        if kind not in body:
            continue
        value = str(body.get(kind) or "").strip()
        if value:
            lookup_kind = "llm" if kind == "agent" else kind
            allowed = {item["id"] for item in state["available"].get(lookup_kind) or []}
            if value not in allowed:
                raise forbidden(f"{kind} 服务商不在该空间可用范围内：{value}")
        selection[kind] = {"active": value}
    merged = space_settings.merge_space_settings(current, {"providers": selection})
    registry.update_space(_data_root(request), space_id, settings=merged,
                          actor_user_id=session.user_id,
                          action="space.providers.active")
    identity.space["settings"] = merged
    updated = _provider_state(request, identity)
    return {"ok": True, **updated, "settings": merged.get("providers") or {}}


# ---- 蒸馏 / 审批 ----


def _distill_allowed(identity: access.SpaceIdentity) -> None:
    allowed = identity.is_manager or (identity.can_write and identity.memory_access == "all")
    if not allowed:
        raise forbidden("蒸馏需要 memory_access=all 且 writer+，或空间 owner/admin")


@router.post("/spaces/{space_id}/distill")
async def run_distill(request: Request, space_id: str,
                      session: SessionContext = Depends(require_session)) -> Any:
    identity = resolve_space_scope(request, space_id)
    _distill_allowed(identity)
    body = await json_body(request, allow_empty=True)
    effective = providers.config_for_space(identity.space or {}, _config(request))
    llm_config = {**(effective.get("llm") or {}),
                  "model": str(body.get("model") or (effective.get("llm") or {}).get("model") or "")}
    result = distill.distill_space(identity.space_dir, llm_config,
                                   actor=session.user_id, actor_name=session.user["name"],
                                   max_entries=int(body.get("max") or 6))
    registry.audit(_data_root(request), actor_kind="admin_session",
                   actor_user_id=session.user_id, space_id=space_id,
                   action="space.distill", target=None,
                   detail={"drafts": len(result.get("drafts") or []),
                           "dropped": len(result.get("dropped") or [])})
    return {"ok": result.get("ok", False), "spaceId": space_id, **result}


@router.get("/spaces/{space_id}/distill/drafts")
async def list_distill_drafts(request: Request, space_id: str, status: str | None = None,
                              session: SessionContext = Depends(require_session)) -> Any:
    identity = resolve_space_scope(request, space_id)
    _distill_allowed(identity)
    resolved = space_settings.resolve_space_settings(identity.space or {}, _config(request))
    hours = int((resolved.get("distill") or {}).get("autoPublishHours") or 0)
    auto = memory_store.auto_publish_due(identity.space_dir, hours)
    items = memory_store.list_unpublished(identity.space_dir, status)
    rows = [{
        "uri": entry["uri"], "title": entry["title"], "type": entry["type"],
        "reviewStatus": entry.get("reviewStatus"), "sources": entry.get("sources") or [],
        "distilledAt": entry.get("distilledAt"), "rulesVersion": entry.get("rulesVersion"),
        "author": entry.get("author"), "authorName": entry.get("authorName"),
    } for entry in items]
    return {"ok": True, "drafts": rows, "autoPublished": auto,
            "autoPublishHours": hours}


@router.post("/spaces/{space_id}/distill/drafts/approve")
async def approve_draft(request: Request, space_id: str,
                        session: SessionContext = Depends(require_session)) -> Any:
    identity = resolve_space_scope(request, space_id)
    _manager(identity)
    body = await json_body(request)
    try:
        result = memory_store.set_review_status(
            identity.space_dir, str(body.get("uri") or ""), "published",
            actor=session.user_id, actor_name=session.user["name"])
    except ValueError as error:
        raise invalid_argument(str(error))
    registry.audit(_data_root(request), actor_kind="admin_session",
                   actor_user_id=session.user_id, space_id=space_id,
                   action="space.distill.publish", target=result["uri"])
    return result


@router.post("/spaces/{space_id}/distill/drafts/reject")
async def reject_draft(request: Request, space_id: str,
                       session: SessionContext = Depends(require_session)) -> Any:
    identity = resolve_space_scope(request, space_id)
    _manager(identity)
    body = await json_body(request)
    reason = str(body.get("reason") or "").strip()
    if not reason:
        raise invalid_argument("驳回必须填写 reason")
    try:
        result = memory_store.set_review_status(
            identity.space_dir, str(body.get("uri") or ""), "rejected",
            actor=session.user_id, actor_name=session.user["name"], reason=reason)
    except ValueError as error:
        raise invalid_argument(str(error))
    registry.audit(_data_root(request), actor_kind="admin_session",
                   actor_user_id=session.user_id, space_id=space_id,
                   action="space.distill.reject", target=result["uri"],
                   detail={"reason": reason})
    return result


@router.get("/spaces/{space_id}/distill/settings")
async def get_distill_settings(request: Request, space_id: str,
                               session: SessionContext = Depends(require_session)) -> Any:
    identity = resolve_space_scope(request, space_id)
    resolved = space_settings.resolve_space_settings(identity.space or {}, _config(request))
    return {"ok": True, "settings": resolved.get("distill") or {},
            "canManage": identity.is_manager}


@router.patch("/spaces/{space_id}/distill/settings")
async def patch_distill_settings(request: Request, space_id: str,
                                 session: SessionContext = Depends(require_session)) -> Any:
    identity = resolve_space_scope(request, space_id)
    _manager(identity)
    body = await json_body(request)
    current = space_settings.resolve_space_settings(identity.space or {}, _config(request))
    patch = {"distill": body.get("settings") if isinstance(body.get("settings"), dict) else body}
    merged = space_settings.merge_space_settings(current, patch)
    registry.update_space(_data_root(request), space_id, settings=merged,
                          actor_user_id=session.user_id, action="space.distill.settings")
    return {"ok": True, "settings": merged.get("distill") or {}}


# ---- 统计 ----


@router.get("/spaces/{space_id}/stats")
async def space_stats(request: Request, space_id: str,
                      session: SessionContext = Depends(require_session)) -> Any:
    identity = resolve_space_scope(request, space_id)
    libraries = access.libraries(identity.space_dir, identity)
    stats = memory_store.space_stats(identity.space_dir, libraries)
    stats.update(storage.directory_stats(identity.space_dir))
    from capture import count_captures
    stats["captures"] = count_captures(identity.space_dir,
                                       access.visible_user_ids(identity.space_dir, identity))
    stats["members"] = len(registry.list_members(_data_root(request), space_id))
    return {"ok": True, "stats": stats}


# ---- 人物画像（soul） ----


def _soul_target(request: Request, identity: access.SpaceIdentity, space_id: str,
                 layer: str, user_id: str | None) -> tuple[str, bool]:
    """解析要操作哪一层的画像，并返回 (目标用户 id, 当前会话能否编辑)。"""
    if layer not in soul.LAYERS:
        raise invalid_argument("layer 只能是 self 或 space")
    if layer == "space":
        return identity.user_id, identity.is_manager
    target = str(user_id or identity.user_id)
    if target != identity.user_id:
        _manager(identity)
        if registry.member_of(_data_root(request), space_id, target) is None:
            raise not_found(f"成员不存在：{target}")
        return target, True
    return target, identity.can_write


@router.get("/spaces/{space_id}/soul")
async def get_space_soul(request: Request, space_id: str, layer: str = "self",
                         userId: str | None = None,
                         session: SessionContext = Depends(require_session)) -> Any:
    identity = resolve_space_scope(request, space_id)
    target, can_edit = _soul_target(request, identity, space_id, layer, userId)
    return {"ok": True, "soul": soul.read_soul(identity.space_dir, layer, target),
            "layer": layer, "targetUserId": target, "canEdit": can_edit}


@router.put("/spaces/{space_id}/soul")
async def put_space_soul(request: Request, space_id: str,
                         session: SessionContext = Depends(require_session)) -> Any:
    identity = resolve_space_scope(request, space_id)
    body = await json_body(request)
    layer = str(body.get("layer") or "self")
    target, can_edit = _soul_target(request, identity, space_id, layer, body.get("userId"))
    if not can_edit:
        raise forbidden("没有编辑该人物画像的权限")
    with soul.locked(identity.space_dir, layer, target):
        current = soul.read_soul(identity.space_dir, layer, target)
        expected = body.get("expectedUpdated")
        if expected and expected != current.get("updated"):
            raise ApiError("conflict", "画像已被更新，请刷新后重试")
        mode = str(body.get("mode") or "replace").lower()
        if mode == "replace":
            result = soul.write_soul(identity.space_dir, layer, target, body.get("content"))
            action = "space.soul.replace"
        elif mode == "merge":
            effective = providers.config_for_space(identity.space or {}, _config(request))
            result = agent.merge_soul(identity.space_dir, layer, target, body.get("content"), effective)
            action = "space.soul.merge"
        else:
            raise invalid_argument("mode 只能是 replace 或 merge")
    if not result.get("ok"):
        return result_response(result)
    registry.audit(_data_root(request), actor_kind="admin_session",
                   actor_user_id=session.user_id, space_id=space_id,
                   action=action, target=f"{layer}:{target}",
                   detail={"mode": mode, "charCount": result.get("charCount"),
                           "model": result.get("model")})
    return result_response({**result, "mode": mode, "layer": layer,
                            "targetUserId": target,
                            "soul": soul.read_soul(identity.space_dir, layer, target)})


@router.get("/spaces/{space_id}/soul/history")
async def get_soul_history(request: Request, space_id: str, layer: str = "self",
                           userId: str | None = None,
                           session: SessionContext = Depends(require_session)) -> Any:
    identity = resolve_space_scope(request, space_id)
    target, can_edit = _soul_target(request, identity, space_id, layer, userId)
    return {"ok": True, "versions": soul.list_history(identity.space_dir, layer, target),
            "layer": layer, "targetUserId": target, "canEdit": can_edit}


@router.get("/spaces/{space_id}/soul/history/{name}")
async def get_soul_version(request: Request, space_id: str, name: str, layer: str = "self",
                           userId: str | None = None,
                           session: SessionContext = Depends(require_session)) -> Any:
    identity = resolve_space_scope(request, space_id)
    target, can_edit = _soul_target(request, identity, space_id, layer, userId)
    version = soul.read_version(identity.space_dir, layer, target, name)
    if version is None:
        raise not_found(f"画像版本不存在：{name}")
    return {"ok": True, "version": version, "layer": layer,
            "targetUserId": target, "canEdit": can_edit}


@router.post("/spaces/{space_id}/soul/rollback")
async def rollback_soul(request: Request, space_id: str,
                        session: SessionContext = Depends(require_session)) -> Any:
    identity = resolve_space_scope(request, space_id)
    body = await json_body(request)
    layer = str(body.get("layer") or "self")
    target, can_edit = _soul_target(request, identity, space_id, layer, body.get("userId"))
    if not can_edit:
        raise forbidden("没有编辑该人物画像的权限")
    name = str(body.get("name") or "")
    version = soul.read_version(identity.space_dir, layer, target, name)
    if version is None:
        raise not_found(f"画像版本不存在：{name}")
    with soul.locked(identity.space_dir, layer, target):
        current = soul.read_soul(identity.space_dir, layer, target)
        expected = body.get("expectedUpdated")
        if expected and expected != current.get("updated"):
            raise ApiError("conflict", "画像已被更新，请刷新后重试")
        result = soul.write_soul(identity.space_dir, layer, target, version["content"])
    if not result.get("ok"):
        return result_response(result)
    registry.audit(_data_root(request), actor_kind="admin_session",
                   actor_user_id=session.user_id, space_id=space_id,
                   action="space.soul.rollback", target=f"{layer}:{target}",
                   detail={"name": name, "charCount": result.get("charCount")})
    return result_response({**result, "layer": layer, "targetUserId": target,
                            "version": name,
                            "soul": soul.read_soul(identity.space_dir, layer, target)})


# ---- 空间规则 ----


@router.get("/spaces/{space_id}/rules")
async def list_rules(request: Request, space_id: str,
                     session: SessionContext = Depends(require_session)) -> Any:
    identity = resolve_space_scope(request, space_id)
    return {"ok": True, "rules": memory_store.list_rules(identity.space_dir),
            "canEdit": identity.is_manager}


@router.get("/spaces/{space_id}/rules/{name}")
async def get_rule(request: Request, space_id: str, name: str,
                   session: SessionContext = Depends(require_session)) -> Any:
    identity = resolve_space_scope(request, space_id)
    rule = memory_store.read_rule(identity.space_dir, name)
    if rule is None:
        raise not_found(f"规则不存在：{name}")
    rule["canEdit"] = identity.is_manager
    return {"ok": True, "rule": rule}


@router.put("/spaces/{space_id}/rules/{name}")
async def put_rule(request: Request, space_id: str, name: str,
                   session: SessionContext = Depends(require_session)) -> Any:
    identity = resolve_space_scope(request, space_id)
    _manager(identity)
    body = await json_body(request)
    old = memory_store.read_rule(identity.space_dir, name)
    try:
        rule = memory_store.write_rule(identity.space_dir, name, str(body.get("content") or ""))
    except ValueError as error:
        raise invalid_argument(str(error))
    _snapshot_rule(request, space_id, name, old, session.user_id)
    identity.space["settings"] = identity.space.get("settings") or {}
    registry.audit(_data_root(request), actor_kind="admin_session",
                   actor_user_id=session.user_id, space_id=space_id,
                   action="space.rules.write", target=name,
                   detail={"sha256": rule["sha256"], "previous": (old or {}).get("sha256")})
    return {"ok": True, "rule": rule}


def _snapshot_rule(request: Request, space_id: str, name: str,
                   old: dict[str, Any] | None, user_id: str) -> None:
    """把旧版本存到 <data_root>/state/rule_history/，便于回溯。"""
    if not old:
        return
    directory = os.path.join(_data_root(request), "state", "rule_history", space_id)
    os.makedirs(directory, exist_ok=True)
    stamp = old.get("updatedAt", "").replace(":", "").replace("-", "").replace("+", "_")
    path = os.path.join(directory, f"{name}-{stamp}.md")
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(old["content"])


@router.get("/spaces/{space_id}/rules/{name}/history")
async def rule_history(request: Request, space_id: str, name: str,
                       session: SessionContext = Depends(require_session)) -> Any:
    identity = resolve_space_scope(request, space_id)
    directory = os.path.join(_data_root(request), "state", "rule_history", space_id)
    rows: list[dict[str, Any]] = []
    try:
        names = sorted(os.listdir(directory), reverse=True)
    except FileNotFoundError:
        names = []
    for filename in names:
        if not filename.startswith(f"{name}-") or not filename.endswith(".md"):
            continue
        path = os.path.join(directory, filename)
        rows.append({"file": filename, "updatedAt": filename[len(name) + 1:-3],
                     "bytes": os.path.getsize(path)})
    current = memory_store.read_rule(identity.space_dir, name)
    return {"ok": True, "versions": rows, "current": current}


# ---- 回收站 ----


@router.get("/trash")
async def list_trash(request: Request,
                     session: SessionContext = Depends(require_system_admin)) -> Any:
    data_root = _data_root(request)
    rows = registry.list_spaces(data_root, user_id=None, view="all", status="trashed")
    config = _config(request)
    trash = storage.trash_config(config)
    result = []
    for space in rows:
        item = dict(space)
        item["trashPath"] = space.get("trashedTo")
        item["trashedFrom"] = space.get("trashedFrom")
        item["retentionDays"] = trash["retentionDays"]
        result.append(item)
    return {"ok": True, "spaces": result, "trash": trash}


@router.post("/trash/{space_id}/restore")
async def restore_trash(request: Request, space_id: str,
                        session: SessionContext = Depends(require_system_admin)) -> Any:
    data_root = _data_root(request)
    space = registry.get_space(data_root, space_id)
    if space is None:
        raise not_found("空间不存在")
    storage.restore_from_trash(space, data_root, _config(request))
    registry.restore_space(data_root, space_id, actor_user_id=session.user_id)
    return {"ok": True, "id": space_id}


@router.post("/trash/{space_id}/purge")
async def purge_trash(request: Request, space_id: str,
                      session: SessionContext = Depends(require_system_admin)) -> Any:
    body = await json_body(request, allow_empty=True)
    if body.get("confirm") is not True:
        raise invalid_argument("彻底删除需要 confirm: true")
    data_root = _data_root(request)
    space = registry.get_space(data_root, space_id)
    if space is None:
        raise not_found("空间不存在")
    if space.get("status") != "trashed":
        raise ApiError("conflict", "只能彻底删除回收站里的空间")
    storage.remove_trash_dir(space, data_root, _config(request))
    registry.purge_space(data_root, space_id, actor_user_id=session.user_id)
    return {"ok": True, "id": space_id}


# ---- 存储迁移（系统管理员） ----


@router.post("/spaces/{space_id}/storage/validate")
async def validate_storage(request: Request, space_id: str,
                           session: SessionContext = Depends(require_system_admin)) -> Any:
    body = await json_body(request)
    data_root = _data_root(request)
    rel = storage.validate_storage_path(data_root, str(body.get("path") or ""),
                                        space_id=space_id,
                                        others=registry.all_spaces(data_root))
    target = os.path.join(data_root, *rel.split("/"))
    return {"ok": True, "path": rel, "absolute": target,
            "exists": os.path.exists(target),
            "empty": (not os.path.exists(target)) or (os.path.isdir(target) and not os.listdir(target))}


@router.post("/spaces/{space_id}/storage/migrate")
async def migrate_storage(request: Request, space_id: str,
                          session: SessionContext = Depends(require_system_admin)) -> Any:
    body = await json_body(request)
    data_root = _data_root(request)
    space = registry.get_space(data_root, space_id)
    if space is None:
        raise not_found("空间不存在")
    if space.get("status") != "active":
        raise ApiError("space_not_writable", "只有 active 空间能迁移")
    rel = storage.validate_storage_path(data_root, str(body.get("path") or ""),
                                        space_id=space_id,
                                        others=registry.all_spaces(data_root))
    target = os.path.join(data_root, *rel.split("/"))
    if os.path.exists(target) and (not os.path.isdir(target) or os.listdir(target)):
        raise ApiError("invalid_storage_path", "目标目录必须不存在或为空")
    source = storage.resolve_space_dir(space, data_root)
    registry.update_space(data_root, space_id, status="migrating",
                          actor_user_id=session.user_id, action="space.storage.migrate.start")
    try:
        if os.path.isdir(target):
            os.rmdir(target)
        shutil.copytree(source, target, symlinks=False)
        registry.update_space(data_root, space_id, storage_mode="custom",
                              storage_path=rel, status="active",
                              actor_user_id=session.user_id, action="space.storage.migrate")
    except Exception as error:  # noqa: BLE001 - 失败回滚状态，指针不动
        if os.path.isdir(target):
            shutil.rmtree(target, ignore_errors=True)
        registry.update_space(data_root, space_id, status="active",
                              actor_user_id=session.user_id, action="space.storage.migrate.failed")
        raise ApiError("migration_failed", f"迁移失败，指针未改：{error}")
    trash = storage.trash_config(_config(request)) if storage.trash_config(_config(request))["enabled"] else None
    archived = None
    if trash:
        try:
            stamp = __import__("datetime").datetime.now().astimezone().strftime("%Y%m%d%H%M%S")
            archive = os.path.join(data_root, trash["path"], "migrated", f"{space_id}-{stamp}")
            os.makedirs(os.path.dirname(archive), exist_ok=True)
            shutil.move(source, archive)
            archived = os.path.relpath(archive, data_root)
        except OSError:
            archived = None
    return {"ok": True, "id": space_id, "storagePath": rel, "archived": archived}
