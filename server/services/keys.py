"""API Key 用例。"""

from __future__ import annotations

from typing import Any

from server.core.errors import ApiError, forbidden, invalid_argument, not_found
from server.repositories import registry


def list_keys(*, data_root: str, session, space_id: str | None = None,
              status: str | None = None) -> dict[str, Any]:
    """只列当前登录用户自己的 key（系统管理员也不能查看他人的 key）。"""
    rows = registry.list_keys(data_root, owner_id=session.user_id, space_id=space_id,
                              status=status)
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
    return {"ok": True, "view": "mine", "keys": rows}


def create_key(*, data_root: str, session, body: dict[str, Any]) -> dict[str, Any]:
    requested_owner = str(body.get("ownerUserId") or "").strip()
    if requested_owner and requested_owner != session.user_id:
        raise forbidden("只能为自己创建 key")
    grants = body.get("grants")
    if not isinstance(grants, list):
        raise ApiError("grants_required", "新建 key 必须至少关联一个空间")
    return registry.create_key(data_root, session.user_id, str(body.get("name") or ""), grants,
                               body.get("expiresAt"), actor_user_id=session.user_id)


def _owned_key_or_404(data_root: str, session, key_id: str) -> dict[str, Any]:
    """按 owner 限定查找；他人的 key 一律当作不存在，避免暴露 key ID 是否存在。"""
    rows = [row for row in registry.list_keys(data_root, owner_id=session.user_id)
            if row["id"] == key_id]
    if not rows:
        raise not_found("key 不存在")
    return rows[0]


def patch_key(*, data_root: str, session, key_id: str, body: dict[str, Any]) -> dict[str, Any]:
    _owned_key_or_404(data_root, session, key_id)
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
    _owned_key_or_404(data_root, session, key_id)
    return registry.rotate_key(data_root, key_id, actor_user_id=session.user_id)


def reveal_key(*, data_root: str, session, key_id: str) -> dict[str, Any]:
    _owned_key_or_404(data_root, session, key_id)
    return registry.reveal_key(data_root, key_id, actor_user_id=session.user_id)


def revoke_key(*, data_root: str, session, key_id: str) -> dict[str, Any]:
    _owned_key_or_404(data_root, session, key_id)
    return registry.revoke_key(data_root, key_id, actor_user_id=session.user_id)
