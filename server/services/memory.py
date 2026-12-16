"""记忆用例：读写/检索/分享/反思/召回/soul/树。"""

from __future__ import annotations

from typing import Any

from server.core.errors import ApiError, invalid_argument
from server.domain import access
from server.domain import quota as quota_rules
from server.core import redact as redact_mod
from server.core.settings import space_language
from server.domain import agent
from server.domain import scope
from server.domain import soul
from server.repositories import memory_store
from server.repositories import registry
from server.repositories import search_store

from .common import effective_config, entry_payload, vectors_path


def list_spaces(*, data_root: str, ctx: access.SpaceIdentity) -> dict[str, Any]:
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


def current_space(*, ctx: access.SpaceIdentity) -> dict[str, Any]:
    return {"ok": True, "space": ctx.public_view(), "spaceId": ctx.space_id}


def resolve_scope(*, body: dict[str, Any], space_id: str | None = None) -> dict[str, Any]:
    info = scope.from_payload(body)
    return {"ok": True, "scope": info, "spaceId": space_id}


def write_memory(*, ctx: access.SpaceIdentity, body: dict[str, Any]) -> dict[str, Any]:
    access.require_write(ctx)
    layer = access.write_layer(ctx, body.get("layer"))
    settings = ctx.space.get("settings") if isinstance(ctx.space.get("settings"), dict) else {}
    memory_settings = settings.get("memory") if isinstance(settings, dict) else None
    if isinstance(memory_settings, dict):
        max_bytes = memory_settings.get("maxEntryBytes")
        if isinstance(max_bytes, (int, float)) and int(max_bytes) > 0:
            if len(str(body.get("content") or "").encode("utf-8")) > int(max_bytes):
                raise ApiError("entry_too_large",
                               f"正文超过单条上限（{int(max_bytes)} 字节）")
        if memory_settings.get("redactSecrets") is True:
            safe, kinds = redact_mod.redact(str(body.get("content") or ""))
            if kinds:
                body = {**body, "content": safe}
    quota_rules.enforce_write_quota(
        ctx.space_dir, settings, access.libraries(ctx.space_dir, ctx),
        incoming_bytes=len(str(body.get("title") or "").encode("utf-8"))
        + len(str(body.get("content") or "").encode("utf-8")) + 256)
    result = memory_store.write_entry(ctx.space_dir, body, layer=layer, author=ctx.user_id,
                                      author_name=ctx.user_name)
    if result.get("ok"):
        result["spaceId"] = ctx.space_id
    return result


def read_memory(*, ctx: access.SpaceIdentity, body: dict[str, Any], admin: bool = False) -> dict[str, Any]:
    uri = str(body.get("uri") or "")
    entry = access.get_visible_entry(ctx.space_dir, ctx, uri, "read")
    payload = entry_payload(entry)
    payload["readOnly"] = not access.can_write_entry(ctx, entry)
    payload["spaceId"] = ctx.space_id
    if admin:
        payload["canDelete"] = access.can_delete_entry(ctx, entry)
        payload["canShare"] = access.can_share_entry(ctx, entry)
    return payload


def edit_memory(*, ctx: access.SpaceIdentity, body: dict[str, Any]) -> dict[str, Any]:
    access.require_write(ctx)
    uri = str(body.get("uri") or "")
    access.get_visible_entry(ctx.space_dir, ctx, uri, "edit")
    result = memory_store.edit_entry(ctx.space_dir, body)
    if result.get("ok"):
        result["spaceId"] = ctx.space_id
    return result


def search_memory(*, data_root: str, app_config: dict[str, Any], ctx: access.SpaceIdentity, body: dict[str, Any]) -> dict[str, Any]:
    libraries = access.libraries(ctx.space_dir, ctx)
    settings = ctx.space.get("settings") if isinstance(ctx.space.get("settings"), dict) else {}
    result = search_store.search(ctx.space_dir, body,
                                 effective_config(app_config, ctx.space).get("embedding") or {},
                                 libraries=libraries,
                                 vectors_path=vectors_path(data_root, ctx.space_id),
                                 retrieval=settings.get("retrieval") or {})
    if result.get("ok"):
        result["spaceId"] = ctx.space_id
    return result


def list_memory(*, ctx: access.SpaceIdentity, body: dict[str, Any]) -> dict[str, Any]:
    libraries = access.libraries(ctx.space_dir, ctx)
    result = memory_store.list_entries(ctx.space_dir, body, libraries)
    result["spaceId"] = ctx.space_id
    return result


def forget_memory(*, data_root: str, ctx: access.SpaceIdentity, body: dict[str, Any],
                  actor_kind: str, actor_user_id: str | None, api_key_id: str | None = None,
                  require_reason_for_others: bool = False) -> dict[str, Any]:
    access.require_write(ctx)
    if body.get("confirm") is not True:
        return {"ok": False, "message": "删除必须显式传 confirm: true。"}
    uri = str(body.get("uri") or "")
    entry = access.get_visible_entry(ctx.space_dir, ctx, uri, "delete")
    if entry["layer"] == memory_store.LAYER_SELF and entry["author"] != ctx.user_id:
        if require_reason_for_others:
            reason = str(body.get("reason") or "").strip()
            if not reason:
                raise invalid_argument("代删他人个人层记忆必须填写原因（reason）")
        else:
            return {"ok": False, "message": "key 不能代删他人个人层记忆；请用后台会话"}
    result = memory_store.forget_entry(ctx.space_dir, body)
    if result.get("ok"):
        detail = {"author": entry.get("author")}
        if require_reason_for_others:
            detail["reason"] = str(body.get("reason") or "")
        registry.audit(data_root, actor_kind=actor_kind,
                       actor_user_id=actor_user_id, api_key_id=api_key_id,
                       space_id=ctx.space_id, action="memory.forget",
                       target=uri, detail=detail)
        result["spaceId"] = ctx.space_id
    return result


def overview_memory(*, ctx: access.SpaceIdentity) -> dict[str, Any]:
    libraries = access.libraries(ctx.space_dir, ctx)
    entries = memory_store.scan_entries(ctx.space_dir, libraries)
    return {"ok": True, "spaceId": ctx.space_id, "content": memory_store.overview_text(entries)}


def share_memory(*, data_root: str, ctx: access.SpaceIdentity, body: dict[str, Any],
                 actor_kind: str = "admin_session", actor_user_id: str | None = None,
                 api_key_id: str | None = None, audit: bool = False,
                 require_write: bool = True) -> dict[str, Any]:
    if require_write:
        access.require_write(ctx)
    uri = str(body.get("uri") or "")
    access.get_visible_entry(ctx.space_dir, ctx, uri, "share")
    result = memory_store.share_entry(ctx.space_dir, uri, shared_by=ctx.user_id,
                                      shared_by_name=ctx.user_name)
    if result.get("ok"):
        result["spaceId"] = ctx.space_id
        if audit:
            registry.audit(data_root, actor_kind=actor_kind,
                           actor_user_id=actor_user_id, api_key_id=api_key_id,
                           space_id=ctx.space_id, action="memory.share",
                           target=uri, detail={"copy": result.get("uri")})
    return result


def reflect_memory(*, data_root: str, app_config: dict[str, Any], ctx: access.SpaceIdentity,
                   body: dict[str, Any]) -> dict[str, Any]:
    libraries = access.libraries(ctx.space_dir, ctx)
    result = agent.memory_reflect(ctx.space_dir, body,
                                  effective_config(app_config, ctx.space), libraries,
                                  vectors_path(data_root, ctx.space_id),
                                  language=space_language(ctx.space))
    result["spaceId"] = ctx.space_id
    return result


def recall_memory(*, data_root: str, app_config: dict[str, Any], ctx: access.SpaceIdentity,
                  body: dict[str, Any]) -> dict[str, Any]:
    if scope.normalize_mode(body.get("scopeMode")) is None:
        return {"ok": False, "message": f"scopeMode 只能是 {' / '.join(scope.SCOPE_MODES)}"}
    soul_layer = str(body.get("soulLayer") or "self")
    if soul_layer not in soul.LAYERS:
        return {"ok": False, "message": "soulLayer 只能是 self 或 space"}
    libraries = access.libraries(ctx.space_dir, ctx)
    result = search_store.recall(ctx.space_dir, body,
                                 effective_config(app_config, ctx.space).get("embedding") or {},
                                 libraries=libraries,
                                 vectors_path=vectors_path(data_root, ctx.space_id))
    result["soul"] = (soul.read_soul(ctx.space_dir, soul_layer, ctx.user_id)
                      if body.get("includeSoul") is not False else None)
    from server.services import skills as skill_service
    extra = skill_service.recall_skills(data_root=data_root, ctx=ctx, body=body)
    if extra:
        result.update(extra)
        if extra.get("skillsTruncated"):
            result["note"] = "；".join(filter(None, [result.get("note"),
                                                    "技能块超出预算，已截断"]))
    result["spaceId"] = ctx.space_id
    return result


def read_soul(*, ctx: access.SpaceIdentity, body: dict[str, Any]) -> dict[str, Any]:
    layer = str(body.get("layer") or "self")
    if layer not in soul.LAYERS:
        return {"ok": False, "message": "layer 只能是 self 或 space"}
    return {"ok": True, "soul": soul.read_soul(ctx.space_dir, layer, ctx.user_id),
            "spaceId": ctx.space_id}


def write_soul(*, data_root: str, app_config: dict[str, Any], ctx: access.SpaceIdentity,
               body: dict[str, Any], actor_kind: str = "api_key", api_key_id: str | None = None) -> dict[str, Any]:
    access.require_write(ctx)
    layer = access.write_layer(ctx, body.get("layer"))
    result = agent.merge_soul(ctx.space_dir, layer, ctx.user_id, body.get("content"),
                              effective_config(app_config, ctx.space),
                              language=space_language(ctx.space))
    if result.get("ok"):
        result["spaceId"] = ctx.space_id
        registry.audit(data_root, actor_kind=actor_kind,
                       actor_user_id=ctx.user_id, api_key_id=api_key_id,
                       space_id=ctx.space_id, action="soul.update",
                       target=f"{layer}/SOUL.md",
                       detail={"charCount": result.get("charCount"),
                               "model": result.get("model")})
    return result


def memory_tree(*, ctx: access.SpaceIdentity) -> dict[str, Any]:
    libraries = access.libraries(ctx.space_dir, ctx)
    return {"ok": True, "spaceId": ctx.space_id,
            "files": memory_store.walk_tree(ctx.space_dir, libraries)}
