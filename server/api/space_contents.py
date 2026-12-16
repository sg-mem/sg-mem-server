"""后台空间内容浏览 API（只读）：真实文件 / 个人视角虚拟文件 / 数据库快照。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Request

from server.api.auth import SessionContext, require_session, resolve_space_scope
from server.api.http_utils import json_body, result_response
from server.services import space_contents as contents_service


router = APIRouter(prefix="/admin/api", tags=["admin"])


def _root(request: Request) -> str:
    return str(request.app.state.config["data_dir"])


@router.get("/spaces/{space_id}/contents/real/files")
async def real_files(request: Request, space_id: str, path: str = "",
                     limit: int = 5000,
                     session: SessionContext = Depends(require_session)) -> Any:
    identity = resolve_space_scope(request, space_id)
    return result_response(contents_service.real_files(identity=identity, path=path, limit=limit))


@router.get("/spaces/{space_id}/contents/real/file")
async def real_file(request: Request, space_id: str, path: str,
                    session: SessionContext = Depends(require_session)) -> Any:
    identity = resolve_space_scope(request, space_id)
    return result_response(contents_service.real_file_content(identity=identity, path=path))


@router.post("/spaces/{space_id}/contents/virtual/tree")
async def virtual_tree(request: Request, space_id: str,
                       session: SessionContext = Depends(require_session)) -> Any:
    identity = resolve_space_scope(request, space_id)
    return result_response(contents_service.virtual_files(
        data_root=_root(request), identity=identity, body=await json_body(request, allow_empty=True)))


@router.post("/spaces/{space_id}/contents/virtual/file")
async def virtual_file(request: Request, space_id: str,
                       session: SessionContext = Depends(require_session)) -> Any:
    identity = resolve_space_scope(request, space_id)
    return result_response(contents_service.virtual_file_content(
        data_root=_root(request), identity=identity, body=await json_body(request)))


@router.get("/spaces/{space_id}/contents/database")
async def database_contents(request: Request, space_id: str, limit: int = 100,
                            session: SessionContext = Depends(require_session)) -> Any:
    identity = resolve_space_scope(request, space_id)
    return result_response(contents_service.database_contents(
        data_root=_root(request), identity=identity, limit=limit))
