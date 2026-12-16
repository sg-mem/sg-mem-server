"""后台账号 API：当前资料 / 改密码（薄入口）。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Request

from server.api.auth import SessionContext, require_session
from server.api.http_utils import json_body
from server.services import users as users_service


router = APIRouter(prefix="/admin/api", tags=["admin"])


def _root(request: Request) -> str:
    return str(request.app.state.config["data_dir"])


@router.get("/me")
async def me(request: Request, session: SessionContext = Depends(require_session)) -> Any:
    return users_service.me_view(data_root=_root(request), session=session)


@router.post("/me/password")
async def change_password(request: Request, session: SessionContext = Depends(require_session)) -> Any:
    result = users_service.change_my_password(data_root=_root(request), session=session,
                                              body=await json_body(request))
    # 密码变更后让该用户的其他登录会话立即失效，只保留当前操作的这个会话。
    request.app.state.sessions.revoke_user(session.user_id, keep_token=session.session_id)
    return result
