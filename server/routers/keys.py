"""后台密钥 API：列表 / 创建 / 改名 / 轮换 / 撤销。

创建后 grants 与 expiresAt 不可修改（409 key_grants_locked）；要换授权只能新建 key。
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Request

import registry
from auth import SessionContext, require_session
from errors import ApiError, forbidden, invalid_argument, not_found
from http_utils import json_body, result_response

router = APIRouter(prefix="/admin/api", tags=["admin"])


def _data_root(request: Request) -> str:
    return str(request.app.state.config["data_dir"])


def _can_manage(session: SessionContext, key: dict[str, Any]) -> bool:
    return session.role == "admin" or key.get("ownerUserId") == session.user_id


@router.get("/keys")
async def list_keys(request: Request, view: str = "mine", userId: str | None = None,
                    spaceId: str | None = None, status: str | None = None,
                    session: SessionContext = Depends(require_session)) -> Any:
    data_root = _data_root(request)
    if session.role == "admin" and view == "all":
        owner = userId
    else:
        owner = session.user_id
    rows = registry.list_keys(data_root, owner_id=owner, space_id=spaceId, status=status)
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
    return {"ok": True, "view": "all" if (session.role == "admin" and view == "all") else "mine",
            "keys": rows}


@router.post("/keys")
async def create_key(request: Request, session: SessionContext = Depends(require_session)) -> Any:
    body = await json_body(request)
    data_root = _data_root(request)
    owner = str(body.get("ownerUserId") or session.user_id)
    if owner != session.user_id and session.role != "admin":
        raise forbidden("只有系统管理员能代别人建 key")
    grants = body.get("grants")
    if not isinstance(grants, list):
        raise ApiError("grants_required", "新建 key 必须至少关联一个空间")
    result = registry.create_key(data_root, owner, str(body.get("name") or ""), grants,
                                 body.get("expiresAt"), actor_user_id=session.user_id)
    return result


@router.patch("/keys/{key_id}")
async def patch_key(request: Request, key_id: str,
                    session: SessionContext = Depends(require_session)) -> Any:
    data_root = _data_root(request)
    rows = [row for row in registry.list_keys(data_root) if row["id"] == key_id]
    if not rows:
        raise not_found("key 不存在")
    key = rows[0]
    if not _can_manage(session, key):
        raise forbidden("无权管理这把 key")
    body = await json_body(request)
    if "grants" in body or "expiresAt" in body or "expires_at" in body:
        raise ApiError("key_grants_locked", "key 授权与过期时间在创建后不可修改，请新建 key")
    if "name" not in body:
        raise invalid_argument("只允许修改 name")
    return registry.rename_key(data_root, key_id, str(body.get("name") or ""),
                               actor_user_id=session.user_id)


@router.post("/keys/{key_id}/rotate")
async def rotate_key(request: Request, key_id: str,
                     session: SessionContext = Depends(require_session)) -> Any:
    data_root = _data_root(request)
    rows = [row for row in registry.list_keys(data_root) if row["id"] == key_id]
    if not rows:
        raise not_found("key 不存在")
    if not _can_manage(session, rows[0]):
        raise forbidden("无权管理这把 key")
    return registry.rotate_key(data_root, key_id, actor_user_id=session.user_id)


@router.post("/keys/{key_id}/revoke")
async def revoke_key(request: Request, key_id: str,
                     session: SessionContext = Depends(require_session)) -> Any:
    data_root = _data_root(request)
    rows = [row for row in registry.list_keys(data_root) if row["id"] == key_id]
    if not rows:
        raise not_found("key 不存在")
    if not _can_manage(session, rows[0]):
        raise forbidden("无权管理这把 key")
    return registry.revoke_key(data_root, key_id, actor_user_id=session.user_id)
