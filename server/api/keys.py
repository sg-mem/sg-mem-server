"""后台密钥 API（薄入口）。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Request

from server.api.auth import SessionContext, require_session
from server.api.http_utils import json_body
from server.services import keys as keys_service


router = APIRouter(prefix="/admin/api", tags=["admin"])


def _root(request: Request) -> str:
    return str(request.app.state.config["data_dir"])


@router.get("/keys")
async def list_keys(request: Request, spaceId: str | None = None, status: str | None = None,
                    session: SessionContext = Depends(require_session)) -> Any:
    return keys_service.list_keys(data_root=_root(request), session=session,
                                  space_id=spaceId, status=status)


@router.post("/keys")
async def create_key(request: Request, session: SessionContext = Depends(require_session)) -> Any:
    return keys_service.create_key(data_root=_root(request), session=session, body=await json_body(request))


@router.patch("/keys/{key_id}")
async def patch_key(request: Request, key_id: str, session: SessionContext = Depends(require_session)) -> Any:
    return keys_service.patch_key(data_root=_root(request), session=session, key_id=key_id, body=await json_body(request))


@router.post("/keys/{key_id}/rotate")
async def rotate_key(request: Request, key_id: str, session: SessionContext = Depends(require_session)) -> Any:
    return keys_service.rotate_key(data_root=_root(request), session=session, key_id=key_id)


@router.post("/keys/{key_id}/reveal")
async def reveal_key(request: Request, key_id: str, session: SessionContext = Depends(require_session)) -> Any:
    return keys_service.reveal_key(data_root=_root(request), session=session, key_id=key_id)


@router.post("/keys/{key_id}/revoke")
async def revoke_key(request: Request, key_id: str, session: SessionContext = Depends(require_session)) -> Any:
    return keys_service.revoke_key(data_root=_root(request), session=session, key_id=key_id)
