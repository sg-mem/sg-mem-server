"""后台账号 API：当前资料 / 改密码。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Request

import registry
from auth import SessionContext, require_session
from errors import invalid_argument, unauthorized
from http_utils import json_body

router = APIRouter(prefix="/admin/api", tags=["admin"])


def _data_root(request: Request) -> str:
    return str(request.app.state.config["data_dir"])


@router.get("/me")
async def me(request: Request, session: SessionContext = Depends(require_session)) -> Any:
    data_root = _data_root(request)
    spaces = registry.list_spaces(data_root, user_id=session.user_id, view="mine")
    keys = registry.list_keys(data_root, owner_id=session.user_id, status="active")
    return {
        "ok": True,
        "user": session.user,
        "isSystemAdmin": session.role == "admin",
        "spaces": spaces,
        "keyCount": len(keys),
    }


@router.post("/me/password")
async def change_password(request: Request,
                          session: SessionContext = Depends(require_session)) -> Any:
    body = await json_body(request)
    old = str(body.get("oldPassword") or "")
    new = str(body.get("password") or body.get("newPassword") or "")
    if not new:
        raise invalid_argument("新密码不能为空")
    if old:
        if registry.verify_password(_data_root(request), session.user["name"], old) is None:
            raise unauthorized("当前密码不正确")
    result = registry.change_password(_data_root(request), session.user_id, new,
                                      actor_user_id=session.user_id)
    return {"ok": True, "message": "密码已更新；API key 不受影响", **result}
