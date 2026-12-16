"""技能用例：客户端检索/读取/召回 + 管理端审核/策展/结晶 + 调度入口。"""

from __future__ import annotations

import datetime
import threading
from typing import Any

from server.core import cron
from server.core import settings as space_settings
from server.core.errors import (
    ApiError,
    forbidden,
    invalid_argument,
    skill_not_found,
)
from server.domain import access
from server.domain import agent as agent_mod
from server.domain import skill_agent
from server.domain import skills as skill_rules
from server.repositories import db
from server.repositories import memory_store
from server.repositories import registry
from server.repositories import skill_store
from server.repositories.memory_store.paths import member_dir, public_dir

from .common import effective_config


LAYER_SELF = skill_store.LAYER_SELF
LAYER_SPACE = skill_store.LAYER_SPACE
_RUN_LOCKS: dict[str, threading.RLock] = {}
_RUN_LOCKS_GUARD = threading.RLock()


def _run_lock(key: str) -> threading.RLock:
    with _RUN_LOCKS_GUARD:
        lock = _RUN_LOCKS.get(key)
        if lock is None:
            lock = threading.RLock()
            _RUN_LOCKS[key] = lock
        return lock


def _int(value: Any, default: int, minimum: int, maximum: int) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return default
    return max(minimum, min(maximum, int(value)))


def _layer(value: Any, *, allow_all: bool = False) -> str:
    text = str(value or ("all" if allow_all else "")).strip().lower()
    if allow_all and text in ("", "all"):
        return "all"
    if text not in (LAYER_SELF, LAYER_SPACE):
        raise invalid_argument("layer 只能是 self / space" + (" / all" if allow_all else ""))
    return text


def _client_scopes(ctx: access.SpaceIdentity, layer: str) -> list[tuple[str, str | None]]:
    if layer == LAYER_SELF:
        return [(LAYER_SELF, ctx.user_id)]
    if layer == LAYER_SPACE:
        return [(LAYER_SPACE, None)]
    return [(LAYER_SELF, ctx.user_id), (LAYER_SPACE, None)]


def _iso_ms(value: str | None) -> float:
    try:
        return datetime.datetime.fromisoformat(str(value)).timestamp() * 1000
    except (TypeError, ValueError):
        return 0.0


def _audit(identity: access.SpaceIdentity, data_root: str, action: str, target: str,
           detail: dict[str, Any] | None = None) -> None:
    registry.audit(data_root, actor_kind="admin_session", actor_user_id=identity.user_id,
                   space_id=identity.space_id, action=action, target=target, detail=detail)


def _label(layer: str, owner: str | None, name: str, version: int | None = None) -> str:
    base = f"{layer}/{owner}/{name}" if layer == LAYER_SELF else f"{layer}/{name}"
    return f"{base}@v{version}" if version is not None else base


# ---------------------------------------------------------------------------
# 客户端：只读 published
# ---------------------------------------------------------------------------

def search_client(*, data_root: str, ctx: access.SpaceIdentity,
                  body: dict[str, Any]) -> dict[str, Any]:
    layer = _layer(body.get("layer"), allow_all=True)
    query = str(body.get("query") or "").strip()
    if query == "":
        raise invalid_argument("query 不能为空")
    limit = _int(body.get("limit"), 8, 1, 50)
    tags = body.get("tags")
    result = skill_store.search_skills(ctx.space_dir, _client_scopes(ctx, layer), query=query,
                                       tags=tags if isinstance(tags, list) else None,
                                       limit=limit)
    if not result.get("ok"):
        raise invalid_argument(str(result.get("message") or "检索失败"))
    result["spaceId"] = ctx.space_id
    return result


def _sanitize_skill(loaded: dict[str, Any]) -> dict[str, Any]:
    return {
        "name": loaded.get("name"),
        "layer": loaded.get("layer"),
        "ownerUserId": loaded.get("ownerUserId"),
        "title": loaded.get("title"),
        "description": loaded.get("description"),
        "tags": list(loaded.get("tags") or []),
        "version": loaded.get("version"),
        "updatedAt": loaded.get("publishedAt") or loaded.get("createdAt"),
        "publishedAt": loaded.get("publishedAt"),
        "content": loaded.get("content"),
        "evidence": [
            {"uri": row.get("uri"), "summary": row.get("summary"), "at": row.get("at")}
            for row in loaded.get("evidence") or []
        ],
    }


def _published_for(ctx: access.SpaceIdentity, layer: str, name: str) -> dict[str, Any] | None:
    owner = ctx.user_id if layer == LAYER_SELF else None
    return skill_store.published_skill(ctx.space_dir, layer, owner, name)


def read_client(*, data_root: str, ctx: access.SpaceIdentity,
                body: dict[str, Any], surface: str = "client") -> dict[str, Any]:
    name = str(body.get("name") or "").strip()
    if name == "":
        raise invalid_argument("name 不能为空")
    layer_value = str(body.get("layer") or "").strip().lower()
    if layer_value not in ("", "all", LAYER_SELF, LAYER_SPACE):
        raise invalid_argument("layer 只能是 self / space / all")
    layers = ([layer_value] if layer_value in (LAYER_SELF, LAYER_SPACE)
              else [LAYER_SELF, LAYER_SPACE])
    for layer in layers:
        try:
            loaded = _published_for(ctx, layer, name)
        except ValueError as error:
            raise invalid_argument(str(error)) from error
        if loaded is None:
            continue
        skill_store.record_usage(
            data_root, space_id=ctx.space_id, layer=layer, skill_name=name,
            skill_owner_id=str(loaded.get("ownerUserId") or ""),
            version=int(loaded.get("version") or 0), event="read",
            user_id=ctx.user_id, api_key_id=ctx.key_id, surface=surface)
        return {"ok": True, "spaceId": ctx.space_id, "skill": _sanitize_skill(loaded)}
    raise skill_not_found(f"技能不存在或未发布：{name}")


def list_client(*, data_root: str, ctx: access.SpaceIdentity,
                body: dict[str, Any]) -> dict[str, Any]:
    layer = _layer(body.get("layer"), allow_all=True)
    limit = _int(body.get("limit"), 20, 1, 100)
    offset = _int(body.get("offset"), 0, 0, 1_000_000)
    tag = str(body.get("tag") or "").strip()
    rows: list[dict[str, Any]] = []
    for scope_layer, owner in _client_scopes(ctx, layer):
        for row in skill_store.list_skills(ctx.space_dir, scope_layer, owner):
            if tag and tag.lower() not in {str(item).lower() for item in row.get("tags") or []}:
                continue
            rows.append(row)
    rows.sort(key=lambda item: str(item.get("updatedAt") or ""), reverse=True)
    return {"ok": True, "spaceId": ctx.space_id, "skills": rows[offset:offset + limit],
            "total": len(rows)}


def recall_skills(*, data_root: str, ctx: access.SpaceIdentity,
                  body: dict[str, Any]) -> dict[str, Any]:
    """recall 的技能扩展；includeSkills 未显式 true 时返回空，不影响现有客户端。"""
    if body.get("includeSkills") is not True:
        return {}
    limit = _int(body.get("skillsLimit"), 3, 1, 10)
    budget = _int(body.get("skillsBudgetChars"), 800, 100, 2000)
    query = str(body.get("query") or body.get("context") or "").strip()
    rows = skill_store.scan_published(ctx.space_dir,
                                      [(LAYER_SELF, ctx.user_id), (LAYER_SPACE, None)])
    # 同名 self 优先；space 版本去重不重复注入。
    names_self = {str(row["name"]) for row in rows if row.get("layer") == LAYER_SELF}
    rows = [row for row in rows
            if row.get("layer") == LAYER_SELF or str(row["name"]) not in names_self]
    if query:
        from server.repositories import search_store
        tokens, phrase = search_store.tokenize(query)
        scored = []
        for row in rows:
            entry = {"title": row.get("title") or "", "tags": row.get("tags") or [],
                     "body": f"{row.get('description') or ''}\n{row.get('content') or ''}",
                     "updatedAt": _iso_ms(row.get("updatedAt")), "uri": str(row.get("name"))}
            scored.append((search_store.keyword_score(entry, tokens, phrase), row))
        scored.sort(key=lambda item: item[0], reverse=True)
        rows = [row for _, row in scored]
    else:
        rows.sort(key=lambda item: str(item.get("updatedAt") or ""), reverse=True)
    selected = rows[:limit]
    lines: list[str] = []
    used = 0
    truncated = False
    for row in selected:
        layer = row.get("layer")
        line = f"- {row.get('title')}（{layer}/{row.get('name')}）：{row.get('description') or ''}"
        if used + len(line) + 1 > budget:
            truncated = True
            break
        lines.append(line)
        used += len(line) + 1
    if truncated:
        selected = selected[:len(lines)]
    if not lines:
        return {"skills": [], "skillText": "", "skillsTruncated": False}
    header = f"## 可用技能（{len(lines)} 个；需要时用 skill_read / skills/read 读取正文）"
    skill_text = header + "\n" + "\n".join(lines)
    for row in selected:
        skill_store.record_usage(
            data_root, space_id=ctx.space_id, layer=str(row.get("layer")),
            skill_name=str(row.get("name")),
            skill_owner_id=str(row.get("ownerUserId") or ""),
            version=int(row.get("currentVersion") or 0), event="recall",
            user_id=ctx.user_id, api_key_id=ctx.key_id, surface="client")
    skills = [{
        "name": row.get("name"), "layer": row.get("layer"),
        "ownerUserId": row.get("ownerUserId"), "title": row.get("title"),
        "description": row.get("description"), "tags": row.get("tags") or [],
        "version": row.get("currentVersion"), "updatedAt": row.get("updatedAt"),
    } for row in selected]
    return {"skills": skills, "skillText": skill_text,
            "skillsTruncated": truncated}


# ---------------------------------------------------------------------------
# 管理端：按层解析、权限、列表/详情
# ---------------------------------------------------------------------------

def _member_ids(data_root: str, space_id: str) -> list[str]:
    return [str(row.get("userId")) for row in registry.list_members(data_root, space_id)]


def _ensure_member(data_root: str, space_id: str, user_id: str) -> str:
    target = str(user_id or "").strip()
    if target == "" or target not in set(_member_ids(data_root, space_id)):
        raise skill_not_found("成员不存在或不在当前空间")
    return target


def _target(identity: access.SpaceIdentity, data_root: str, layer: str,
            user_id: str | None) -> tuple[str, str | None, bool]:
    """返回 (layer, owner, 是否本人)；校验查看/管理范围。"""
    if layer == LAYER_SPACE:
        return LAYER_SPACE, None, False
    target = str(user_id or identity.user_id)
    target = _ensure_member(data_root, identity.space_id, target)
    own = target == identity.user_id
    if not own and not identity.is_manager:
        raise forbidden("无权查看该成员的技能")
    return LAYER_SELF, target, own


def _can_manage(identity: access.SpaceIdentity, layer: str, own: bool) -> bool:
    return identity.is_manager if layer == LAYER_SPACE else own


def _require_manage(identity: access.SpaceIdentity, layer: str, own: bool) -> None:
    if not _can_manage(identity, layer, own):
        if layer == LAYER_SPACE:
            raise forbidden("需要空间 owner/admin 权限")
        raise forbidden("个人技能只有本人可以管理")


def admin_list(*, data_root: str, identity: access.SpaceIdentity,
               query: dict[str, Any]) -> dict[str, Any]:
    layer = _layer(query.get("layer"), allow_all=True)
    status = str(query.get("status") or "").strip()
    text = str(query.get("q") or "").strip().lower()
    limit = _int(query.get("limit"), 50, 1, 200)
    offset = _int(query.get("offset"), 0, 0, 1_000_000)
    rows: list[dict[str, Any]] = []
    if layer in (LAYER_SPACE, "all"):
        rows.extend(skill_store.list_skills(identity.space_dir, LAYER_SPACE,
                                            include_unpublished=identity.is_manager))
    if layer in (LAYER_SELF, "all"):
        target = str(query.get("userId") or identity.user_id)
        target = _ensure_member(data_root, identity.space_id, target)
        own = target == identity.user_id
        if not own and not identity.is_manager:
            raise forbidden("无权查看该成员的技能")
        rows.extend(skill_store.list_skills(identity.space_dir, LAYER_SELF, target,
                                            include_unpublished=own))
    if layer == "all" and identity.is_manager and not query.get("userId"):
        for member_id in _member_ids(data_root, identity.space_id):
            if member_id == identity.user_id:
                continue
            rows.extend(skill_store.list_skills(identity.space_dir, LAYER_SELF, member_id))
    if status:
        rows = [row for row in rows if row.get("status") == status]
    if text:
        rows = [row for row in rows
                if text in str(row.get("name") or "").lower()
                or text in str(row.get("title") or "").lower()]
    rows.sort(key=lambda item: str(item.get("updatedAt") or ""), reverse=True)
    total = len(rows)
    pending = len([row for row in rows if row.get("status") == "in_review"])
    return {"ok": True, "spaceId": identity.space_id, "skills": rows[offset:offset + limit],
            "total": total, "pendingReview": pending, "canManage": identity.is_manager}


def _audit_reviews(data_root: str, space_id: str, layer: str, name: str,
                   owner: str | None = None) -> list[dict[str, Any]]:
    rows = registry.list_audit(data_root, limit=50, space_id=space_id,
                               action_prefix="skill.",
                               target_prefix=_label(layer, owner, name) + "@")
    return [{"action": row.get("action"), "target": row.get("target"),
             "actor": row.get("actorUserId"), "ts": row.get("ts"),
             "detail": row.get("detail")} for row in rows]


def admin_detail(*, data_root: str, identity: access.SpaceIdentity, layer: str,
                 name: str, user_id: str | None = None) -> dict[str, Any]:
    layer, owner, own = _target(identity, data_root, layer, user_id)
    loaded = skill_store.read_skill(identity.space_dir, layer, owner, name)
    if loaded is None:
        raise skill_not_found(f"技能不存在：{name}")
    meta = loaded["meta"]
    manager_view = own or (layer == LAYER_SPACE and identity.is_manager)
    versions = []
    for item in sorted(meta.get("versions") or [], key=lambda row: int(row.get("version") or 0),
                       reverse=True):
        if not manager_view and item.get("status") != "published":
            continue
        versions.append({key: item.get(key) for key in
                         ("version", "status", "hash", "createdAt", "updatedAt", "publishedAt",
                          "archivedAt", "rejectedAt", "reviewedBy", "reviewNote", "confidence",
                          "rulesVersion", "model", "promptVersion", "mergedFrom", "splitFrom")}
                        | {"evidenceCount": len(item.get("evidence") or [])})
    published = skill_store.published_version(meta)
    opened = skill_store.open_version(meta)
    current_content = None
    if published is not None:
        current_content = skill_store.read_version(identity.space_dir, layer, owner, name,
                                                   int(published["version"]))["content"]
    draft_content = None
    if opened is not None and manager_view:
        draft_content = skill_store.read_version(identity.space_dir, layer, owner, name,
                                                 int(opened["version"]))["content"]
    evidence = []
    item = (opened or published) if manager_view else published
    for row in (item or {}).get("evidence") or []:
        evidence.append({"uri": row.get("uri"), "summary": row.get("summary"),
                         "sessionId": row.get("sessionId"), "at": row.get("at")})
    usage = skill_store.usage_stats(data_root, space_id=identity.space_id, layer=layer,
                                    skill_name=name, skill_owner_id=owner or "")
    stale = False
    if published is not None:
        last = (usage.get("lastReadAt") or usage.get("lastRecallAt")
                or published.get("publishedAt") or published.get("createdAt"))
        try:
            moment = datetime.datetime.fromisoformat(str(last))
            stale = datetime.datetime.now().astimezone() - moment > datetime.timedelta(days=90)
        except (TypeError, ValueError):
            stale = False
    return {
        "ok": True, "spaceId": identity.space_id,
        "skill": skill_store.summary(meta) | {"canManage": _can_manage(identity, layer, own),
                                              "canForceArchive": identity.is_manager},
        "versions": versions, "currentContent": current_content,
        "draftContent": draft_content, "evidence": evidence, "usage": usage,
        "stale": stale,
        "reviews": _audit_reviews(data_root, identity.space_id, layer, name, owner),
    }


def admin_version(*, data_root: str, identity: access.SpaceIdentity, layer: str,
                  name: str, version: int, user_id: str | None = None) -> dict[str, Any]:
    layer, owner, own = _target(identity, data_root, layer, user_id)
    loaded = skill_store.read_skill(identity.space_dir, layer, owner, name)
    if loaded is None:
        raise skill_not_found(f"技能不存在：{name}")
    item = skill_store.version_entry(loaded["meta"], int(version))
    if item is None:
        raise skill_not_found(f"版本不存在：{name} v{version}")
    visible_all = own or (layer == LAYER_SPACE and identity.is_manager)
    if not visible_all and item.get("status") != "published":
        raise skill_not_found("版本不可见")
    return {"ok": True, "spaceId": identity.space_id,
            "version": skill_store.read_version(identity.space_dir, layer, owner, name,
                                                int(version))}


def admin_edit(*, data_root: str, identity: access.SpaceIdentity, layer: str,
               name: str, version: int, user_id: str | None,
               body: dict[str, Any]) -> dict[str, Any]:
    layer, owner, own = _target(identity, data_root, layer, user_id)
    _require_manage(identity, layer, own)
    title = description = tags = None
    if any(key in body for key in ("title", "description", "tags")):
        loaded = skill_store.read_skill(identity.space_dir, layer, owner, name)
        if loaded is None:
            raise skill_not_found(f"技能不存在：{name}")
        title, description, tags = skill_rules.validate_fields(
            title=body.get("title", loaded["meta"].get("title")),
            description=body.get("description", loaded["meta"].get("description")),
            tags=body.get("tags", loaded["meta"].get("tags")))
    content = None
    if body.get("content") is not None:
        content = skill_rules.validate_content(body["content"])
        content, _ = skill_rules.scrub_content(content)
    evidence = None
    if isinstance(body.get("evidence"), list):
        evidence = skill_rules.validate_evidence(identity.space_dir, layer, owner,
                                                 body["evidence"])
    confidence = (skill_rules.validate_confidence(body["confidence"])
                  if body.get("confidence") is not None else None)
    result = skill_store.edit_version(
        identity.space_dir, layer, owner, name=name, version=int(version),
        expected_updated=str(body.get("expectedUpdated") or "") or None,
        title=title, description=description, tags=tags, content=content,
        evidence=evidence, confidence=confidence)
    _audit(identity, data_root, "skill.draft.update", _label(layer, owner, name, version),
           {"by": "admin"})
    return {"ok": True, "spaceId": identity.space_id, "skill": skill_store.summary(result["meta"])}


def _quality(identity: access.SpaceIdentity, layer: str, owner: str | None,
             name: str, version: int, app_config: dict[str, Any]) -> dict[str, Any]:
    loaded = skill_store.read_skill(identity.space_dir, layer, owner, name)
    if loaded is None:
        raise skill_not_found(f"技能不存在：{name}")
    item = skill_store.version_entry(loaded["meta"], int(version))
    if item is None:
        raise skill_not_found(f"版本不存在：{name} v{version}")
    content = skill_store.read_version(identity.space_dir, layer, owner, name,
                                       int(version), verify=False)["content"]
    cfg = space_settings.resolve_space_settings(identity.space or {}, app_config).get("skills") or {}
    return skill_rules.quality_gate(layer=layer, owner_user_id=owner, item=item,
                                    content=content, cfg=cfg)


def admin_submit(*, data_root: str, app_config: dict[str, Any],
                 identity: access.SpaceIdentity, layer: str, name: str, version: int,
                 user_id: str | None, body: dict[str, Any]) -> dict[str, Any]:
    layer, owner, own = _target(identity, data_root, layer, user_id)
    _require_manage(identity, layer, own)
    gate = _quality(identity, layer, owner, name, int(version), app_config)
    if not gate["ok"]:
        return {"ok": False, "spaceId": identity.space_id, "blocked": gate["blocked"],
                "notes": gate["notes"], "message": "；".join(gate["blocked"])}
    skill_store.submit_version(identity.space_dir, layer, owner, name=name,
                               version=int(version),
                               expected_updated=str(body.get("expectedUpdated") or "") or None)
    _audit(identity, data_root, "skill.submit", _label(layer, owner, name, version))
    return {"ok": True, "spaceId": identity.space_id}


def admin_publish(*, data_root: str, identity: access.SpaceIdentity, layer: str,
                  name: str, version: int, user_id: str | None,
                  body: dict[str, Any]) -> dict[str, Any]:
    layer, owner, own = _target(identity, data_root, layer, user_id)
    _require_manage(identity, layer, own)
    result = skill_store.publish_version(
        identity.space_dir, layer, owner, name=name, version=int(version),
        reviewed_by=identity.user_id, note=str(body.get("note") or ""),
        expected_updated=str(body.get("expectedUpdated") or "") or None)
    _audit(identity, data_root, "skill.publish", _label(layer, owner, name, version),
           {"fromVersion": int(version)})
    return {"ok": True, "spaceId": identity.space_id, "skill": skill_store.summary(result["meta"])}


def admin_reject(*, data_root: str, identity: access.SpaceIdentity, layer: str,
                 name: str, version: int, user_id: str | None,
                 body: dict[str, Any]) -> dict[str, Any]:
    layer, owner, own = _target(identity, data_root, layer, user_id)
    _require_manage(identity, layer, own)
    reason = str(body.get("reason") or "").strip()
    if reason == "":
        raise invalid_argument("驳回必须填写原因")
    result = skill_store.reject_version(
        identity.space_dir, layer, owner, name=name, version=int(version),
        reviewed_by=identity.user_id, reason=reason,
        expected_updated=str(body.get("expectedUpdated") or "") or None)
    _audit(identity, data_root, "skill.reject", _label(layer, owner, name, version),
           {"reason": reason})
    return {"ok": True, "spaceId": identity.space_id, "skill": skill_store.summary(result["meta"])}


def admin_rollback(*, data_root: str, identity: access.SpaceIdentity, layer: str,
                   name: str, user_id: str | None, body: dict[str, Any]) -> dict[str, Any]:
    layer, owner, own = _target(identity, data_root, layer, user_id)
    _require_manage(identity, layer, own)
    to_version = _int(body.get("toVersion"), 0, 1, 1_000_000)
    if to_version <= 0:
        raise invalid_argument("toVersion 必填")
    result = skill_store.rollback_to(
        identity.space_dir, layer, owner, name=name, to_version=to_version,
        reviewed_by=identity.user_id, reason=str(body.get("reason") or ""),
        expected_updated=str(body.get("expectedUpdated") or "") or None)
    _audit(identity, data_root, "skill.rollback", _label(layer, owner, name, result["version"]),
           {"toVersion": to_version, "reason": str(body.get("reason") or "")})
    return {"ok": True, "spaceId": identity.space_id, "skill": skill_store.summary(result["meta"])}


def admin_archive(*, data_root: str, identity: access.SpaceIdentity, layer: str,
                  name: str, user_id: str | None, body: dict[str, Any]) -> dict[str, Any]:
    layer, owner, own = _target(identity, data_root, layer, user_id)
    forced = layer == LAYER_SELF and not own
    if not own and not identity.is_manager:
        raise forbidden("个人技能只有本人或管理者可以归档")
    if layer == LAYER_SPACE and not identity.is_manager:
        raise forbidden("需要空间 owner/admin 权限")
    reason = str(body.get("reason") or "").strip()
    if reason == "":
        raise invalid_argument("归档必须填写原因")
    result = skill_store.archive_current(
        identity.space_dir, layer, owner, name=name, reviewed_by=identity.user_id,
        reason=reason, expected_updated=str(body.get("expectedUpdated") or "") or None)
    _audit(identity, data_root, "skill.archive.force" if forced else "skill.archive",
           _label(layer, owner, name), {"reason": reason, "forced": forced})
    return {"ok": True, "spaceId": identity.space_id, "skill": skill_store.summary(result["meta"])}


def admin_settings_get(*, app_config: dict[str, Any],
                       identity: access.SpaceIdentity) -> dict[str, Any]:
    resolved = space_settings.resolve_space_settings(identity.space or {}, app_config)
    return {"ok": True, "spaceId": identity.space_id,
            "settings": resolved.get("skills") or {}, "canManage": identity.is_manager}


def admin_settings_patch(*, data_root: str, app_config: dict[str, Any],
                         identity: access.SpaceIdentity, body: dict[str, Any]) -> dict[str, Any]:
    if not identity.is_manager:
        raise forbidden("需要空间 owner/admin 权限")
    current = space_settings.resolve_space_settings(identity.space or {}, app_config)
    patch = {"skills": body.get("settings") if isinstance(body.get("settings"), dict) else body}
    merged = space_settings.merge_space_settings(current, patch)
    registry.update_space(data_root, identity.space_id, settings=merged,
                          actor_user_id=identity.user_id, action="space.skills.settings")
    return {"ok": True, "spaceId": identity.space_id, "settings": merged.get("skills") or {}}


def admin_crystallize(*, data_root: str, app_config: dict[str, Any],
                      identity: access.SpaceIdentity, body: dict[str, Any]) -> dict[str, Any]:
    layer = _layer(body.get("layer"))
    if layer == LAYER_SPACE and not identity.is_manager:
        raise forbidden("手动结晶团队技能需要 owner/admin")
    if layer == LAYER_SELF:
        user_id = str(body.get("userId") or identity.user_id)
        if user_id != identity.user_id:
            raise forbidden("只能触发自己的个人技能结晶")
    else:
        user_id = None
    resolved = space_settings.resolve_space_settings(identity.space or {}, app_config)
    cfg = resolved.get("skills") or {}
    if cfg.get("enabled") is False:
        raise ApiError("conflict", "技能功能未启用（skills.enabled=false）")
    if layer == LAYER_SELF and cfg.get("selfEnabled") is False:
        raise ApiError("conflict", "个人技能结晶未启用（skills.selfEnabled=false）")
    result = skill_agent.crystallize(
        space_dir=identity.space_dir, layer=layer, owner_user_id=user_id,
        app_config=effective_config(app_config, identity.space), skills_cfg=cfg,
        dry_run=body.get("dryRun") is True)
    if body.get("dryRun") is not True:
        _audit(identity, data_root, "skill.crystallize",
               f"{layer}:{user_id}" if layer == LAYER_SELF else layer, {
            "layer": layer, "ownerUserId": user_id,
            "trigger": "manual", "created": len(result.get("created") or []),
            "updated": len(result.get("updated") or []),
            "submitted": len(result.get("submitted") or []),
            "skipped": result.get("note") or "",
        })
    result["spaceId"] = identity.space_id
    return result


def _load_content(identity: access.SpaceIdentity, layer: str, owner: str | None,
                  name: str, version: int | None) -> dict[str, Any]:
    if version is not None:
        loaded = skill_store.read_version(identity.space_dir, layer, owner, name, int(version))
    else:
        loaded = skill_store.published_skill(identity.space_dir, layer, owner, name)
        if loaded is None:
            meta = skill_store.read_skill(identity.space_dir, layer, owner, name)
            if meta and meta["meta"].get("versions"):
                latest = max(meta["meta"]["versions"],
                             key=lambda row: int(row.get("version") or 0))
                loaded = skill_store.read_version(identity.space_dir, layer, owner, name,
                                                  int(latest["version"]))
    if loaded is None:
        raise skill_not_found(f"技能不存在或没有可导出内容：{name}")
    return loaded


def admin_export(*, data_root: str, identity: access.SpaceIdentity, layer: str, name: str,
                 version: int | None = None, user_id: str | None = None) -> dict[str, Any]:
    layer = _layer(layer)
    if layer == LAYER_SELF:
        owner = _ensure_member(data_root, identity.space_id, str(user_id or identity.user_id))
        if owner != identity.user_id:
            raise forbidden("个人技能只有本人可以导出")
        loaded = _load_content(identity, layer, owner, name, version)
    else:
        owner = None
        if identity.is_manager:
            loaded = _load_content(identity, layer, owner, name, version)
        else:
            # 普通成员只能导出已发布内容：不能通过 version 参数拿到未发布草稿。
            if version is None:
                loaded = skill_store.published_skill(identity.space_dir, layer, None, name)
            else:
                loaded = skill_store.read_version(identity.space_dir, layer, None, name,
                                                  int(version))
                if loaded is not None and str(loaded.get("status") or "") != "published":
                    loaded = None
            if loaded is None:
                raise skill_not_found(f"技能不存在或没有可导出内容：{name}")
    tags = ", ".join(str(tag) for tag in loaded.get("tags") or [])
    import json as _json
    head = [
        "---",
        f"name: {loaded.get('name')}",
        f"layer: {layer}",
        f"version: {loaded.get('version')}",
        f"title: {_json.dumps(str(loaded.get('title') or ''), ensure_ascii=False)}",
        f"description: {_json.dumps(str(loaded.get('description') or ''), ensure_ascii=False)}",
        f"tags: [{tags}]",
        "---",
        "",
    ]
    content = "\n".join(head) + str(loaded.get("content") or "").lstrip()
    return {"ok": True, "spaceId": identity.space_id,
            "filename": f"{loaded.get('name')}-SKILL.md", "content": content}


# ---------------------------------------------------------------------------
# 合并 / 拆分（只在后台）
# ---------------------------------------------------------------------------

def _read_for_merge(identity: access.SpaceIdentity, layer: str, owner: str | None,
                    name: str) -> tuple[dict[str, Any], dict[str, Any]]:
    meta = skill_store.read_skill(identity.space_dir, layer, owner, name)
    if meta is None:
        raise skill_not_found(f"技能不存在：{name}")
    current = skill_store.published_version(meta["meta"])
    if current is None:
        latest = max(meta["meta"].get("versions") or [],
                     key=lambda row: int(row.get("version") or 0), default=None)
        current = latest
    if current is None:
        raise skill_not_found(f"技能没有可合并版本：{name}")
    loaded = skill_store.read_version(identity.space_dir, layer, owner, name,
                                      int(current["version"]))
    return meta["meta"], loaded


def admin_merge(*, data_root: str, identity: access.SpaceIdentity,
                body: dict[str, Any]) -> dict[str, Any]:
    sources = body.get("source")
    target = body.get("target")
    if not isinstance(sources, list) or not sources or not isinstance(target, dict):
        raise invalid_argument("merge 需要 source[] 与 target{}")
    layer = _layer(target.get("layer") or (sources[0].get("layer") if isinstance(sources[0], dict)
                                           else None))
    if layer == LAYER_SPACE:
        if not identity.is_manager:
            raise forbidden("团队技能合并需要 owner/admin")
        owner = None
    else:
        owner = identity.user_id
    names = [str(item.get("name") or "") for item in sources if isinstance(item, dict)]
    if len(set(names)) != len(names):
        raise invalid_argument("source 里有重复技能")
    target_name = skill_rules.require_name(str(target.get("name") or ""))
    if target_name in names:
        raise invalid_argument("target 不能同时出现在 source 里")
    title, description, tags = skill_rules.validate_fields(
        title=target.get("title"), description=target.get("description"),
        tags=target.get("tags"))
    content = skill_rules.validate_content(body.get("content"))
    content, _ = skill_rules.scrub_content(content)
    evidence: list[dict[str, Any]] = []
    merged_from: list[str] = []
    confidence_values: list[float] = []
    for item in sources:
        source_layer = _layer(item.get("layer") or layer)
        if source_layer != layer:
            raise invalid_argument("合并只允许同层技能")
        _meta, loaded = _read_for_merge(identity, layer, owner if layer == LAYER_SELF else None,
                                        str(item.get("name") or ""))
        evidence.extend(loaded.get("evidence") or [])
        merged_from.append(f"{layer}:{item.get('name')}@v{loaded.get('version')}")
        if isinstance(loaded.get("confidence"), (int, float)):
            confidence_values.append(float(loaded["confidence"]))
    evidence = skill_rules.validate_evidence(identity.space_dir, layer, owner, evidence)
    confidence = round(min(confidence_values), 3) if confidence_values else 0.6
    result = skill_store.create_draft(
        identity.space_dir, layer, owner, name=target_name, title=title,
        description=description, tags=tags, content=content, evidence=evidence,
        confidence=confidence, rules_version="", model="", prompt_version="",
        merged_from=merged_from)
    _audit(identity, data_root, "skill.merge", _label(layer, owner, target_name, result["version"]),
           {"source": names, "mergedFrom": merged_from,
            "reason": str(body.get("reason") or "")})
    return {"ok": True, "spaceId": identity.space_id, "name": target_name,
            "version": result["version"]}


def admin_split(*, data_root: str, identity: access.SpaceIdentity,
                body: dict[str, Any]) -> dict[str, Any]:
    source = body.get("source")
    parts = body.get("parts")
    if not isinstance(source, dict) or not isinstance(parts, list) or not parts:
        raise invalid_argument("split 需要 source{} 与 parts[]")
    layer = _layer(source.get("layer"))
    if layer == LAYER_SPACE:
        if not identity.is_manager:
            raise forbidden("团队技能拆分需要 owner/admin")
        owner = None
    else:
        owner = identity.user_id
    if len(parts) > 10:
        raise invalid_argument("一次最多拆 10 个 part")
    meta, loaded = _read_for_merge(identity, layer, owner, str(source.get("name") or ""))
    prepared: list[dict[str, Any]] = []
    seen: set[str] = set()
    for part in parts:
        if not isinstance(part, dict):
            raise invalid_argument("part 必须是对象")
        name = skill_rules.require_name(str(part.get("name") or ""))
        if name in seen:
            raise invalid_argument(f"part 名称重复：{name}")
        seen.add(name)
        title, description, tags = skill_rules.validate_fields(
            title=part.get("title"), description=part.get("description"),
            tags=part.get("tags"))
        content = skill_rules.validate_content(part.get("content"))
        prepared.append({"name": name, "title": title, "description": description,
                         "tags": tags, "content": content})
    evidence = skill_rules.validate_evidence(identity.space_dir, layer, owner,
                                             loaded.get("evidence") or [])
    created: list[dict[str, Any]] = []
    for part in prepared:
        result = skill_store.create_draft(
            identity.space_dir, layer, owner, name=part["name"], title=part["title"],
            description=part["description"], tags=part["tags"], content=part["content"],
            evidence=evidence, confidence=loaded.get("confidence"),
            rules_version="", model="", prompt_version="",
            split_from=f"{layer}:{meta.get('name')}@v{loaded.get('version')}")
        created.append({"name": part["name"], "version": result["version"]})
    _audit(identity, data_root, "skill.split", _label(layer, owner, str(meta.get('name'))),
           {"parts": [item["name"] for item in created],
            "reason": str(body.get("reason") or "")})
    return {"ok": True, "spaceId": identity.space_id, "created": created}


# ---------------------------------------------------------------------------
# 调度：公共通道 + 个人通道
# ---------------------------------------------------------------------------

def _meta_get(data_root: str, key: str) -> str | None:
    with db.connection(data_root) as conn:
        return db.get_meta(conn, key)


def _meta_set(data_root: str, key: str, value: str) -> None:
    with db.write_tx(data_root) as conn:
        db.set_meta(conn, key, value)


def _evidence_max(space_dir: str, layer: str, owner: str | None) -> float:
    libraries = ([{"prefix": "public", "base": public_dir(space_dir), "layer": "space"}]
                 if layer == LAYER_SPACE else
                 [{"prefix": f"user/{owner}", "base": member_dir(space_dir, str(owner)),
                   "layer": "self"}])
    entries = memory_store.scan_entries(space_dir, libraries)
    values = [_iso_ms(entry.get("updated")) for entry in entries
              if entry.get("type") in ("experience", "decision", "wiki")]
    return max(values, default=0.0)


def _due(last_iso: str | None, hours: int, now: datetime.datetime) -> bool:
    if not last_iso:
        return True
    try:
        last = datetime.datetime.fromisoformat(last_iso)
    except ValueError:
        return True
    return now - last >= datetime.timedelta(hours=max(1, int(hours)))


def _fail_blocked(data_root: str, key: str, now: datetime.datetime) -> bool:
    count = int(_meta_get(data_root, f"skill_fail_count:{key}") or 0)
    if count < 3:
        return False
    last = _meta_get(data_root, f"skill_fail_at:{key}")
    if not last:
        return False
    try:
        moment = datetime.datetime.fromisoformat(last)
    except ValueError:
        return False
    return now - moment < datetime.timedelta(minutes=30)


def _mark_fail(data_root: str, key: str, now: datetime.datetime) -> None:
    count = int(_meta_get(data_root, f"skill_fail_count:{key}") or 0) + 1
    _meta_set(data_root, f"skill_fail_count:{key}", str(count))
    _meta_set(data_root, f"skill_fail_at:{key}", now.isoformat(timespec="seconds"))


def _mark_ok(data_root: str, key: str, scan_ms: float, now: datetime.datetime) -> None:
    _meta_set(data_root, f"skill_last_run:{key}", now.isoformat(timespec="seconds"))
    _meta_set(data_root, f"skill_last_scan:{key}", str(int(scan_ms)))
    _meta_set(data_root, f"skill_fail_count:{key}", "0")


def run_scheduled(*, data_root: str, config: dict[str, Any], space: dict[str, Any],
                  space_dir: str, resolved: dict[str, Any],
                  now: datetime.datetime | None = None) -> dict[str, Any]:
    now = now or datetime.datetime.now().astimezone()
    cfg = resolved.get("skills") or {}
    space_id = str(space.get("id"))
    if cfg.get("enabled") is False or cfg.get("auto") is False:
        return {}
    schedule = str(cfg.get("schedule") or "").strip()
    if schedule and not cron.matches(schedule, now):
        return {}
    space_cfg = effective_config(config, space)
    if not agent_mod.ready(space_cfg)[0]:
        return {}
    summary: dict[str, Any] = {"public": None, "self": []}

    def spend(layer: str, owner: str | None, scope_key: str) -> dict[str, Any] | None:
        scan_ms = _evidence_max(space_dir, layer, owner)
        last_scan = float(_meta_get(data_root, f"skill_last_scan:{scope_key}") or 0)
        last_run = _meta_get(data_root, f"skill_last_run:{scope_key}")
        if scan_ms <= last_scan:
            return None
        hours = int(cfg.get("minIntervalHours") if layer == LAYER_SPACE
                    else cfg.get("selfMinIntervalHours") or 24)
        if not _due(last_run, hours, now):
            return None
        if _fail_blocked(data_root, scope_key, now):
            return None
        lock = _run_lock(scope_key)
        if not lock.acquire(blocking=False):
            return None
        try:
            scan_ms = _evidence_max(space_dir, layer, owner)
            if scan_ms <= float(_meta_get(data_root, f"skill_last_scan:{scope_key}") or 0):
                return None
            result = skill_agent.crystallize(
                space_dir=space_dir, layer=layer, owner_user_id=owner,
                app_config=space_cfg, skills_cfg=cfg)
            if result.get("ok"):
                _mark_ok(data_root, scope_key, scan_ms, now)
                registry.audit(data_root, actor_kind="system", action="skill.crystallize",
                               space_id=space_id, target=layer,
                               detail={"layer": layer, "ownerUserId": owner,
                                       "trigger": "schedule",
                                       "created": len(result.get("created") or []),
                                       "updated": len(result.get("updated") or []),
                                       "submitted": len(result.get("submitted") or []),
                                       "note": result.get("note") or ""})
            else:
                _mark_fail(data_root, scope_key, now)
            return result
        except Exception as error:  # noqa: BLE001 - 调度不能死
            _mark_fail(data_root, scope_key, now)
            return {"ok": False, "error": str(error)}
        finally:
            lock.release()

    summary["public"] = spend(LAYER_SPACE, None, f"{space_id}:public")

    if cfg.get("selfEnabled") is not False:
        members = [row for row in registry.list_members(data_root, space_id)
                   if not row.get("disabled")]
        members.sort(key=lambda row: str(row.get("userId")))
        if members:
            cursor = int(_meta_get(data_root, f"skill_self_cursor:{space_id}") or 0) % len(members)
            budget = max(1, int(cfg.get("selfMaxUsersPerRun") or 5))
            for step in range(min(budget, len(members))):
                index = (cursor + step) % len(members)
                user_id = str(members[index].get("userId"))
                scope_key = f"{space_id}:self:{user_id}"
                try:
                    result = spend(LAYER_SELF, user_id, scope_key)
                except Exception as error:  # noqa: BLE001
                    result = {"ok": False, "error": str(error)}
                if result is not None:
                    summary["self"].append({"userId": user_id, "result": result})
            _meta_set(data_root, f"skill_self_cursor:{space_id}", str((cursor + budget) % len(members)))
    return summary
