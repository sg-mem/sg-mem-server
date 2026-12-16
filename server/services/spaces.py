"""空间域用例：空间/成员/providers/蒸馏/soul/rules/回收站/存储。"""

from __future__ import annotations

import os
import shutil
from typing import Any

from server.core import providers
from server.core import settings as space_settings
from server.core.settings import space_language
from server.core.errors import ApiError, forbidden, invalid_argument, not_found
from server.domain import access
from server.domain import agent as agent_mod
from server.domain import distill
from server.domain import soul
from server.repositories import memory_store
from server.repositories import registry
from server.repositories import storage

from .common import effective_config


def _manager(identity: access.SpaceIdentity) -> None:
    if not identity.is_manager:
        raise forbidden("需要空间 owner/admin 权限")


def _owner_or_system(identity: access.SpaceIdentity) -> None:
    if not (identity.role == "owner" or identity.is_system_admin):
        raise forbidden("需要空间 owner 权限")


def space_view(*, data_root: str, config: dict[str, Any], identity: access.SpaceIdentity,
               with_stats: bool = False) -> dict[str, Any]:
    space = identity.space or {}
    view = {
        "id": space.get("id"),
        "name": space.get("name"),
        "ownerUserId": space.get("ownerUserId"),
        "status": space.get("status"),
        "storageMode": space.get("storageMode"),
        "storagePath": space.get("storagePath"),
        "settings": space_settings.resolve_space_settings(space, config),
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
        from server.domain.capture import count_captures
        stats["captures"] = count_captures(identity.space_dir,
                                           access.visible_user_ids(identity.space_dir, identity))
        view["stats"] = stats
        view["members"] = len(registry.list_members(data_root, space.get("id")))
    return view


def resolve_current_space(*, data_root: str, session, requested_space_id: str | None, resolve_identity) -> dict[str, Any]:
    if requested_space_id:
        identity = resolve_identity(requested_space_id)
    else:
        spaces = registry.list_spaces(data_root, user_id=session.user_id,
                                      view="mine" if session.role != "admin" else "all")
        active = [space for space in spaces if space.get("status") != "trashed"]
        if not active:
            raise ApiError("space_not_found", "当前没有可用的空间")
        identity = resolve_identity(active[0]["id"])
    return {"ok": True, "space": identity.public_view(), "spaceId": identity.space_id, "spaceDir": identity.space_dir}


def list_spaces(*, data_root: str, session, view: str = "mine", status: str | None = None,
                q: str | None = None) -> dict[str, Any]:
    effective = "all" if (view == "all" and session.role == "admin") else "mine"
    rows = registry.list_spaces(data_root, user_id=session.user_id, view=effective, status=status, q=q)
    result = []
    for space in rows:
        item = dict(space)
        member = registry.member_of(data_root, space["id"], session.user_id)
        item["role"] = "owner" if session.role == "admin" else (member or {}).get("role")
        item["memoryAccess"] = ("all" if (session.role == "admin" or item["role"] in registry.ADMIN_ROLES)
                                else (member or {}).get("memoryAccess"))
        result.append(item)
    return {"ok": True, "view": effective, "spaces": result}


def create_space(*, data_root: str, config: dict[str, Any], session, body: dict[str, Any],
                 resolve_identity) -> dict[str, Any]:
    name = str(body.get("name") or "").strip()
    owner_id = str(body.get("ownerUserId") or session.user_id)
    if owner_id != session.user_id and session.role != "admin":
        raise forbidden("只有系统管理员能代别人建空间")
    max_per_user = int((config.get("spaces") or {}).get("maxPerUser") or 0)
    settings_body = body.get("settings")
    validated = space_settings.validate_space_settings(settings_body) if settings_body else None
    space = registry.create_space(data_root, owner_id, name, settings=validated,
                                  max_per_user=max_per_user, actor_user_id=session.user_id)
    storage.ensure_space_dir(space, data_root, registry.all_spaces(data_root))
    storage.ensure_member_dir(storage.resolve_space_dir(space, data_root), owner_id)
    identity = resolve_identity(space["id"])
    return {"ok": True, "space": space_view(data_root=data_root, config=config, identity=identity)}


def get_space(*, data_root: str, config: dict[str, Any], identity: access.SpaceIdentity) -> dict[str, Any]:
    return {"ok": True, "space": space_view(data_root=data_root, config=config, identity=identity, with_stats=True)}


def patch_space(*, data_root: str, config: dict[str, Any], session, identity: access.SpaceIdentity,
                body: dict[str, Any], resolve_identity) -> dict[str, Any]:
    _manager(identity)
    if body.get("storagePath") is not None or body.get("storageMode") is not None:
        raise forbidden("存储位置只能通过系统管理员的「迁移存储」修改")
    updates: dict[str, Any] = {}
    if "name" in body:
        updates["name"] = str(body.get("name") or "")
    if "settings" in body:
        current = space_settings.resolve_space_settings(identity.space or {}, config)
        merged = space_settings.merge_space_settings(current, body.get("settings") or {})
        updates["settings"] = merged
    if "status" in body:
        if session.role != "admin" and body.get("status") != "archived":
            raise forbidden("只有系统管理员能恢复/归档为其他状态")
        updates["status"] = str(body.get("status"))
    if not updates:
        raise invalid_argument("没有可更新的字段（name/settings/status）")
    registry.update_space(data_root, identity.space_id, actor_user_id=session.user_id, **updates)
    updated = registry.get_space(data_root, identity.space_id) or {}
    identity2 = resolve_identity(identity.space_id)
    identity2.space = updated
    return {"ok": True, "space": space_view(data_root=data_root, config=config, identity=identity2)}


def delete_space(*, data_root: str, config: dict[str, Any], session, identity: access.SpaceIdentity,
                 body: dict[str, Any]) -> dict[str, Any]:
    _owner_or_system(identity)
    if str(body.get("confirm") or "") not in {identity.space.get("name") or "", "DELETE"}:
        raise invalid_argument("删除空间需要二次确认：confirm 传空间名或 DELETE")
    trash = storage.trash_config(config)
    if not trash["enabled"]:
        raise ApiError("trash_disabled", "回收站未启用，当前版本不允许直接物理删除空间")
    moved = storage.move_to_trash(identity.space or {}, data_root, config)
    registry.mark_trashed(data_root, identity.space_id, from_path=moved["from"], to_path=moved["to"],
                          actor_user_id=session.user_id)
    return {"ok": True, "id": identity.space_id, "trashedTo": moved["to"]}


def list_members(*, data_root: str, space_id: str) -> dict[str, Any]:
    return {"ok": True, "members": registry.list_members(data_root, space_id)}


def add_member(*, data_root: str, config: dict[str, Any] | None, session,
               identity: access.SpaceIdentity, body: dict[str, Any]) -> dict[str, Any]:
    _manager(identity)
    user_id = str(body.get("userId") or "").strip()
    if not user_id:
        name = str(body.get("name") or "").strip()
        user = registry.get_user_by_name(data_root, name) if name else None
        if user is None:
            raise not_found("按 userId 或 name 指定一个已存在用户")
        user_id = user["id"]
    role = str(body.get("role") or "writer")
    memory_access = body.get("memoryAccess")
    if not memory_access and config is not None:
        memory_access = ((config.get("spaces") or {}).get("defaultMemoryAccess")) or None
    result = registry.add_member(data_root, identity.space_id, user_id, role=role,
                                 memory_access=memory_access, invited_by=session.user_id)
    storage.ensure_member_dir(identity.space_dir, user_id)
    return {"ok": True, "member": result}


def patch_member(*, data_root: str, session, identity: access.SpaceIdentity, user_id: str, body: dict[str, Any]) -> dict[str, Any]:
    _manager(identity)
    result = registry.update_member(data_root, identity.space_id, user_id,
                                    role=body.get("role"), memory_access=body.get("memoryAccess"),
                                    actor_user_id=session.user_id)
    return {"ok": True, "member": result}


def remove_member(*, data_root: str, session, identity: access.SpaceIdentity, user_id: str) -> dict[str, Any]:
    _manager(identity)
    return registry.remove_member(data_root, identity.space_id, user_id, actor_user_id=session.user_id)


def transfer_owner(*, data_root: str, session, identity: access.SpaceIdentity, body: dict[str, Any]) -> dict[str, Any]:
    _owner_or_system(identity)
    new_owner = str(body.get("userId") or "").strip()
    if not new_owner:
        raise invalid_argument("userId 不能为空")
    return registry.transfer_owner(data_root, identity.space_id, new_owner, actor_user_id=session.user_id)


def provider_state(*, config: dict[str, Any], identity: access.SpaceIdentity) -> dict[str, Any]:
    providers_cfg = config.get("providers") if isinstance(config.get("providers"), dict) else {"embedding": [], "llm": []}
    defaults = config.get("providerDefaults") if isinstance(config.get("providerDefaults"), dict) else {}
    space = identity.space or {}
    available: dict[str, list[dict[str, Any]]] = {}
    all_providers: dict[str, list[dict[str, Any]]] = {}
    active: dict[str, str] = {}
    for kind in ("embedding", "llm"):
        chosen, items, active_id = providers.active_for_space(kind, providers_cfg, defaults, space)
        available[kind] = [providers.public_view(item) for item in items]
        all_providers[kind] = [providers.public_view(item) for item in providers_cfg.get(kind) or [] if item.get("enabled", True)]
        active[kind] = active_id
    return {"available": available, "all": all_providers, "active": active,
            "policy": space.get("providerPolicy") or {}, "defaults": defaults}


def get_providers(*, config: dict[str, Any], identity: access.SpaceIdentity) -> dict[str, Any]:
    state = provider_state(config=config, identity=identity)
    return {"ok": True, **state, "canManagePolicy": identity.is_system_admin, "canSelect": identity.is_manager}


def put_provider_policy(*, data_root: str, config: dict[str, Any], session, identity: access.SpaceIdentity,
                        body: dict[str, Any]) -> dict[str, Any]:
    providers_cfg = config.get("providers") if isinstance(config.get("providers"), dict) else {"embedding": [], "llm": []}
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
    registry.update_space(data_root, identity.space_id, provider_policy=policy,
                          actor_user_id=session.user_id, action="space.providers.policy")
    identity.space["providerPolicy"] = policy
    return {"ok": True, **provider_state(config=config, identity=identity)}


def patch_provider_active(*, data_root: str, config: dict[str, Any], session, identity: access.SpaceIdentity,
                          body: dict[str, Any]) -> dict[str, Any]:
    _manager(identity)
    state = provider_state(config=config, identity=identity)
    current = space_settings.resolve_space_settings(identity.space or {}, config)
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
    registry.update_space(data_root, identity.space_id, settings=merged,
                          actor_user_id=session.user_id, action="space.providers.active")
    identity.space["settings"] = merged
    updated = provider_state(config=config, identity=identity)
    return {"ok": True, **updated, "settings": merged.get("providers") or {}}


def _distill_allowed(identity: access.SpaceIdentity) -> None:
    allowed = identity.is_manager or (identity.can_write and identity.memory_access == "all")
    if not allowed:
        raise forbidden("蒸馏需要 memory_access=all 且 writer+，或空间 owner/admin")


def run_distill(*, data_root: str, config: dict[str, Any], session, identity: access.SpaceIdentity,
                body: dict[str, Any]) -> dict[str, Any]:
    _distill_allowed(identity)
    effective = effective_config(config, identity.space)
    resolved = space_settings.resolve_space_settings(identity.space or {}, config)
    space_model = str((resolved.get("distill") or {}).get("model") or "")
    llm_config = {**(effective.get("llm") or {}),
                  "model": str(body.get("model") or space_model
                               or (effective.get("llm") or {}).get("model") or "")}
    result = distill.distill_space(identity.space_dir, llm_config,
                                   actor=session.user_id, actor_name=session.user["name"],
                                   max_entries=int(body.get("max") or 6),
                                   language=str(resolved.get("language") or "auto"),
                                   user_ids=access.visible_user_ids(identity.space_dir, identity))
    registry.audit(data_root, actor_kind="admin_session", actor_user_id=session.user_id,
                   space_id=identity.space_id, action="space.distill", target=None,
                   detail={"drafts": len(result.get("drafts") or []), "dropped": len(result.get("dropped") or [])})
    return {"ok": result.get("ok", False), "spaceId": identity.space_id, **result}


def list_distill_drafts(*, config: dict[str, Any], identity: access.SpaceIdentity, status: str | None = None) -> dict[str, Any]:
    _distill_allowed(identity)
    resolved = space_settings.resolve_space_settings(identity.space or {}, config)
    hours = int((resolved.get("distill") or {}).get("autoPublishHours") or 0)
    auto = memory_store.auto_publish_due(identity.space_dir, hours)
    items = memory_store.list_unpublished(identity.space_dir, status)
    rows = [{
        "uri": entry["uri"], "title": entry["title"], "type": entry["type"],
        "reviewStatus": entry.get("reviewStatus"), "sources": entry.get("sources") or [],
        "distilledAt": entry.get("distilledAt"), "rulesVersion": entry.get("rulesVersion"),
        "author": entry.get("author"), "authorName": entry.get("authorName"),
    } for entry in items]
    return {"ok": True, "drafts": rows, "autoPublished": auto, "autoPublishHours": hours}


def approve_distill_draft(*, data_root: str, session, identity: access.SpaceIdentity, body: dict[str, Any]) -> dict[str, Any]:
    _manager(identity)
    try:
        result = memory_store.set_review_status(identity.space_dir, str(body.get("uri") or ""), "published",
                                                actor=session.user_id, actor_name=session.user["name"])
    except ValueError as error:
        raise invalid_argument(str(error))
    registry.audit(data_root, actor_kind="admin_session", actor_user_id=session.user_id,
                   space_id=identity.space_id, action="space.distill.publish", target=result["uri"])
    return result


def reject_distill_draft(*, data_root: str, session, identity: access.SpaceIdentity, body: dict[str, Any]) -> dict[str, Any]:
    _manager(identity)
    reason = str(body.get("reason") or "").strip()
    if not reason:
        raise invalid_argument("驳回必须填写 reason")
    try:
        result = memory_store.set_review_status(identity.space_dir, str(body.get("uri") or ""), "rejected",
                                                actor=session.user_id, actor_name=session.user["name"], reason=reason)
    except ValueError as error:
        raise invalid_argument(str(error))
    registry.audit(data_root, actor_kind="admin_session", actor_user_id=session.user_id,
                   space_id=identity.space_id, action="space.distill.reject", target=result["uri"],
                   detail={"reason": reason})
    return result


def get_distill_settings(*, config: dict[str, Any], identity: access.SpaceIdentity) -> dict[str, Any]:
    resolved = space_settings.resolve_space_settings(identity.space or {}, config)
    return {"ok": True, "settings": resolved.get("distill") or {}, "canManage": identity.is_manager}


def patch_distill_settings(*, data_root: str, config: dict[str, Any], session, identity: access.SpaceIdentity,
                           body: dict[str, Any]) -> dict[str, Any]:
    _manager(identity)
    current = space_settings.resolve_space_settings(identity.space or {}, config)
    patch = {"distill": body.get("settings") if isinstance(body.get("settings"), dict) else body}
    merged = space_settings.merge_space_settings(current, patch)
    registry.update_space(data_root, identity.space_id, settings=merged,
                          actor_user_id=session.user_id, action="space.distill.settings")
    return {"ok": True, "settings": merged.get("distill") or {}}


def space_stats(*, data_root: str, identity: access.SpaceIdentity) -> dict[str, Any]:
    libraries = access.libraries(identity.space_dir, identity)
    stats = memory_store.space_stats(identity.space_dir, libraries)
    stats.update(storage.directory_stats(identity.space_dir))
    from server.domain.capture import count_captures
    stats["captures"] = count_captures(identity.space_dir, access.visible_user_ids(identity.space_dir, identity))
    stats["members"] = len(registry.list_members(data_root, identity.space_id))
    return {"ok": True, "stats": stats}


def _soul_target(data_root: str, identity: access.SpaceIdentity, layer: str, user_id: str | None) -> tuple[str, bool]:
    if layer not in soul.LAYERS:
        raise invalid_argument("layer 只能是 self 或 space")
    if layer == "space":
        return identity.user_id, identity.is_manager
    target = str(user_id or identity.user_id)
    if target != identity.user_id:
        _manager(identity)
        if registry.member_of(data_root, identity.space_id, target) is None:
            raise not_found(f"成员不存在：{target}")
        return target, True
    return target, identity.can_write


def get_soul(*, data_root: str, identity: access.SpaceIdentity, layer: str = "self", user_id: str | None = None) -> dict[str, Any]:
    target, can_edit = _soul_target(data_root, identity, layer, user_id)
    return {"ok": True, "soul": soul.read_soul(identity.space_dir, layer, target),
            "layer": layer, "targetUserId": target, "canEdit": can_edit}


def put_soul(*, data_root: str, config: dict[str, Any], session, identity: access.SpaceIdentity, body: dict[str, Any]) -> dict[str, Any]:
    layer = str(body.get("layer") or "self")
    target, can_edit = _soul_target(data_root, identity, layer, body.get("userId"))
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
            effective = effective_config(config, identity.space)
            result = agent_mod.merge_soul(identity.space_dir, layer, target, body.get("content"), effective,
                                          language=space_language(identity.space))
            action = "space.soul.merge"
        else:
            raise invalid_argument("mode 只能是 replace 或 merge")
    if not result.get("ok"):
        return result
    registry.audit(data_root, actor_kind="admin_session", actor_user_id=session.user_id,
                   space_id=identity.space_id, action=action, target=f"{layer}:{target}",
                   detail={"mode": mode, "charCount": result.get("charCount"), "model": result.get("model")})
    return {**result, "mode": mode, "layer": layer, "targetUserId": target,
            "soul": soul.read_soul(identity.space_dir, layer, target)}


def soul_history(*, data_root: str, identity: access.SpaceIdentity, layer: str = "self", user_id: str | None = None) -> dict[str, Any]:
    target, can_edit = _soul_target(data_root, identity, layer, user_id)
    return {"ok": True, "versions": soul.list_history(identity.space_dir, layer, target),
            "layer": layer, "targetUserId": target, "canEdit": can_edit}


def soul_version(*, data_root: str, identity: access.SpaceIdentity, name: str, layer: str = "self", user_id: str | None = None) -> dict[str, Any]:
    target, can_edit = _soul_target(data_root, identity, layer, user_id)
    version = soul.read_version(identity.space_dir, layer, target, name)
    if version is None:
        raise not_found(f"画像版本不存在：{name}")
    return {"ok": True, "version": version, "layer": layer, "targetUserId": target, "canEdit": can_edit}


def soul_rollback(*, data_root: str, session, identity: access.SpaceIdentity, body: dict[str, Any]) -> dict[str, Any]:
    layer = str(body.get("layer") or "self")
    target, can_edit = _soul_target(data_root, identity, layer, body.get("userId"))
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
        return result
    registry.audit(data_root, actor_kind="admin_session", actor_user_id=session.user_id,
                   space_id=identity.space_id, action="space.soul.rollback", target=f"{layer}:{target}",
                   detail={"name": name, "charCount": result.get("charCount")})
    return {**result, "layer": layer, "targetUserId": target, "version": name,
            "soul": soul.read_soul(identity.space_dir, layer, target)}


def list_rules(*, identity: access.SpaceIdentity) -> dict[str, Any]:
    return {"ok": True, "rules": memory_store.list_rules(identity.space_dir), "canEdit": identity.is_manager}


def get_rule(*, identity: access.SpaceIdentity, name: str) -> dict[str, Any]:
    rule = memory_store.read_rule(identity.space_dir, name)
    if rule is None:
        raise not_found(f"规则不存在：{name}")
    rule["canEdit"] = identity.is_manager
    return {"ok": True, "rule": rule}


def _snapshot_rule(data_root: str, space_id: str, name: str, old: dict[str, Any] | None) -> None:
    if not old:
        return
    directory = os.path.join(data_root, "state", "rule_history", space_id)
    os.makedirs(directory, exist_ok=True)
    stamp = old.get("updatedAt", "").replace(":", "").replace("-", "").replace("+", "_")
    path = os.path.join(directory, f"{name}-{stamp}.md")
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(old["content"])


def put_rule(*, data_root: str, session, identity: access.SpaceIdentity, name: str, body: dict[str, Any]) -> dict[str, Any]:
    _manager(identity)
    old = memory_store.read_rule(identity.space_dir, name)
    try:
        rule = memory_store.write_rule(identity.space_dir, name, str(body.get("content") or ""))
    except ValueError as error:
        raise invalid_argument(str(error))
    _snapshot_rule(data_root, identity.space_id, name, old)
    identity.space["settings"] = identity.space.get("settings") or {}
    registry.audit(data_root, actor_kind="admin_session", actor_user_id=session.user_id,
                   space_id=identity.space_id, action="space.rules.write", target=name,
                   detail={"sha256": rule["sha256"], "previous": (old or {}).get("sha256")})
    return {"ok": True, "rule": rule}


def rule_history(*, data_root: str, identity: access.SpaceIdentity, name: str) -> dict[str, Any]:
    directory = os.path.join(data_root, "state", "rule_history", identity.space_id)
    rows: list[dict[str, Any]] = []
    try:
        names = sorted(os.listdir(directory), reverse=True)
    except FileNotFoundError:
        names = []
    for filename in names:
        if not filename.startswith(f"{name}-") or not filename.endswith(".md"):
            continue
        path = os.path.join(directory, filename)
        rows.append({"file": filename, "updatedAt": filename[len(name) + 1:-3], "bytes": os.path.getsize(path)})
    current = memory_store.read_rule(identity.space_dir, name)
    return {"ok": True, "versions": rows, "current": current}


def _space_settings(identity: access.SpaceIdentity, config: dict[str, Any]) -> dict[str, Any]:
    from server.core import settings as settings_mod
    return settings_mod.resolve_space_settings(identity.space, config)


def list_space_backups(*, data_root: str, identity: access.SpaceIdentity,
                       config: dict[str, Any]) -> dict[str, Any]:
    _manager(identity)
    backups = storage.list_space_backups(data_root, identity.space_id)
    settings = _space_settings(identity, config)
    return {"ok": True, "backups": backups,
            "keep": int((settings.get("backup") or {}).get("keep") or 7)}


def create_space_backup(*, data_root: str, identity: access.SpaceIdentity,
                        config: dict[str, Any]) -> dict[str, Any]:
    _manager(identity)
    settings = _space_settings(identity, config)
    backup_cfg = settings.get("backup") or {}
    if backup_cfg.get("enabled") is False:
        raise ApiError("conflict", "空间备份已关闭（settings.backup.enabled=false）")
    keep = int(backup_cfg.get("keep") or 7)
    result = storage.create_space_backup(identity.space_dir, data_root, identity.space_id,
                                         keep=keep)
    registry.audit(data_root, actor_kind="admin_session", actor_user_id=identity.user_id,
                   action="space.backup", target=identity.space_id,
                   detail={"name": result["name"], "bytes": result["bytes"]})
    return {"ok": True, **result}


def restore_space_backup(*, data_root: str, identity: access.SpaceIdentity, name: str,
                         body: dict[str, Any]) -> dict[str, Any]:
    _manager(identity)
    if body.get("confirm") is not True:
        raise invalid_argument("恢复备份需要 confirm: true")
    result = storage.restore_space_backup(identity.space_dir, data_root, identity.space_id, name)
    registry.audit(data_root, actor_kind="admin_session", actor_user_id=identity.user_id,
                   action="space.restore", target=identity.space_id,
                   detail={"name": name, "safety": result.get("safetyBackup")})
    return result


def list_captures(*, data_root: str, identity: Any, body: dict[str, Any]) -> dict[str, Any]:
    from server.domain import access
    from server.domain import capture as capture_mod

    user_ids = access.visible_user_ids(identity.space_dir, identity)
    requested = str(body.get("user") or "").strip()
    if requested:
        if requested not in user_ids:
            raise ApiError("not_found", "看不到这个用户的捕获记录")
        user_ids = [requested]
    day = str(body.get("day") or "").strip() or None
    server = str(body.get("server") or body.get("serverId") or "").strip() or None
    agent = str(body.get("agent") or "").strip() or None
    session_id = str(body.get("sessionId") or body.get("session") or "").strip() or None
    limit = body.get("limit") if isinstance(body.get("limit"), (int, float)) else 50
    entries = capture_mod.list_captures(identity.space_dir, user_ids, day=day,
                                        server=server, agent=agent, session_id=session_id,
                                        limit=int(limit))
    return {"ok": True, "entries": entries, "users": user_ids, "spaceId": identity.space_id}


def list_trash(*, data_root: str, config: dict[str, Any]) -> dict[str, Any]:
    rows = registry.list_spaces(data_root, user_id=None, view="all", status="trashed")
    trash = storage.trash_config(config)
    result = []
    for space in rows:
        item = dict(space)
        item["trashPath"] = space.get("trashedTo")
        item["trashedFrom"] = space.get("trashedFrom")
        item["retentionDays"] = trash["retentionDays"]
        result.append(item)
    return {"ok": True, "spaces": result, "trash": trash}


def restore_trash(*, data_root: str, config: dict[str, Any], session, space_id: str) -> dict[str, Any]:
    space = registry.get_space(data_root, space_id)
    if space is None:
        raise not_found("空间不存在")
    storage.restore_from_trash(space, data_root, config)
    registry.restore_space(data_root, space_id, actor_user_id=session.user_id)
    return {"ok": True, "id": space_id}


def purge_trash(*, data_root: str, config: dict[str, Any], session, space_id: str, body: dict[str, Any]) -> dict[str, Any]:
    if body.get("confirm") is not True:
        raise invalid_argument("彻底删除需要 confirm: true")
    space = registry.get_space(data_root, space_id)
    if space is None:
        raise not_found("空间不存在")
    if space.get("status") != "trashed":
        raise ApiError("conflict", "只能彻底删除回收站里的空间")
    storage.remove_trash_dir(space, data_root, config)
    storage.remove_space_backups(data_root, space_id)
    registry.purge_space(data_root, space_id, actor_user_id=session.user_id)
    return {"ok": True, "id": space_id}


def validate_storage(*, data_root: str, space_id: str, body: dict[str, Any]) -> dict[str, Any]:
    rel = storage.validate_storage_path(data_root, str(body.get("path") or ""), space_id=space_id,
                                        others=registry.all_spaces(data_root))
    target = os.path.join(data_root, *rel.split("/"))
    return {"ok": True, "path": rel, "absolute": target,
            "exists": os.path.exists(target),
            "empty": (not os.path.exists(target)) or (os.path.isdir(target) and not os.listdir(target))}


def migrate_storage(*, data_root: str, config: dict[str, Any], session, space_id: str, body: dict[str, Any]) -> dict[str, Any]:
    space = registry.get_space(data_root, space_id)
    if space is None:
        raise not_found("空间不存在")
    if space.get("status") != "active":
        raise ApiError("space_not_writable", "只有 active 空间能迁移")
    rel = storage.validate_storage_path(data_root, str(body.get("path") or ""), space_id=space_id,
                                        others=registry.all_spaces(data_root))
    target = os.path.join(data_root, *rel.split("/"))
    if os.path.exists(target) and (not os.path.isdir(target) or os.listdir(target)):
        raise ApiError("invalid_storage_path", "目标目录必须不存在或为空")
    source = storage.resolve_space_dir(space, data_root)
    registry.update_space(data_root, space_id, status="migrating", actor_user_id=session.user_id,
                          action="space.storage.migrate.start")
    try:
        if os.path.isdir(target):
            os.rmdir(target)
        shutil.copytree(source, target, symlinks=False)
        registry.update_space(data_root, space_id, storage_mode="custom", storage_path=rel, status="active",
                              actor_user_id=session.user_id, action="space.storage.migrate")
    except Exception as error:  # noqa: BLE001
        if os.path.isdir(target):
            shutil.rmtree(target, ignore_errors=True)
        registry.update_space(data_root, space_id, status="active", actor_user_id=session.user_id,
                              action="space.storage.migrate.failed")
        raise ApiError("migration_failed", f"迁移失败，指针未改：{error}")
    trash = storage.trash_config(config) if storage.trash_config(config)["enabled"] else None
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
