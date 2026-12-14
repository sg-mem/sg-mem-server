"""API Key 用例。"""

from __future__ import annotations

from typing import Any

from server.core.errors import ApiError, forbidden, invalid_argument, not_found
from server.repositories import registry


def _can_manage(session, key: dict[str, Any]) -> bool:
    return session.role == "admin" or key.get("ownerUserId") == session.user_id


def list_keys(*, data_root: str, session, view: str = "mine", user_id: str | None = None,
              space_id: str | None = None, status: str | None = None) -> dict[str, Any]:
    if session.role == "admin" and view == "all":
        owner = user_id
    else:
        owner = session.user_id
    rows = registry.list_keys(data_root, owner_id=owner, space_id=space_id, status=status)
    for row in rows:
        grants = []
        for grant in row.get("grants") or []:
            member = registry.member_of(data_root, grant["spaceId"], row["ownerUserId"]) if grant.get("spaceId") else None
            grants.append({
                **grant,
                "effectiveMemoryAccess": ("all" if member and member["role"] in registry.ADMIN_ROLES
                                          else (member or {}).get("memoryAccess")),
                "role": (member or {}).get("role"),
            })
        row["grants"] = grants
    return {"ok": True, "view": "all" if (session.role == "admin" and view == "all") else "mine", "keys": rows}


def create_key(*, data_root: str, session, body: dict[str, Any]) -> dict[str, Any]:
    owner = str(body.get("ownerUserId") or session.user_id)
    if owner != session.user_id and session.role != "admin":
        raise forbidden("只有系统管理员能代别人建 key")
    grants = body.get("grants")
    if not isinstance(grants, list):
        raise ApiError("grants_required", "新建 key 必须至少关联一个空间")
    return registry.create_key(data_root, owner, str(body.get("name") or ""), grants,
                               body.get("expiresAt"), actor_user_id=session.user_id)


def _get_key_or_404(data_root: str, key_id: str) -> dict[str, Any]:
    rows = [row for row in registry.list_keys(data_root) if row["id"] == key_id]
    if not rows:
        raise not_found("key 不存在")
    return rows[0]


def patch_key(*, data_root: str, session, key_id: str, body: dict[str, Any]) -> dict[str, Any]:
    key = _get_key_or_404(data_root, key_id)
    if not _can_manage(session, key):
        raise forbidden("无权管理这把 key")
    if "expiresAt" in body or "expires_at" in body:
        raise ApiError("key_expires_locked", "key 过期时间在创建后不可修改，请新建 key")
    if "name" not in body and "grants" not in body:
        raise invalid_argument("只允许修改 name 或 grants")
    result: dict[str, Any] | None = None
    if "name" in body:
        result = registry.rename_key(data_root, key_id, str(body.get("name") or ""), actor_user_id=session.user_id)
    if "grants" in body:
        grants = body.get("grants")
        if not isinstance(grants, list):
            raise invalid_argument("grants 必须是数组")
        result = registry.update_key_grants(data_root, key_id, grants, actor_user_id=session.user_id)
    return result  # type: ignore[return-value]


def rotate_key(*, data_root: str, session, key_id: str) -> dict[str, Any]:
    key = _get_key_or_404(data_root, key_id)
    if not _can_manage(session, key):
        raise forbidden("无权管理这把 key")
    return registry.rotate_key(data_root, key_id, actor_user_id=session.user_id)


def revoke_key(*, data_root: str, session, key_id: str) -> dict[str, Any]:
    key = _get_key_or_404(data_root, key_id)
    if not _can_manage(session, key):
        raise forbidden("无权管理这把 key")
    return registry.revoke_key(data_root, key_id, actor_user_id=session.user_id)
