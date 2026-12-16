"""技能 HTTP 入口：客户端只读 + 管理端审核/策展（薄路由，业务在 services）。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Request

from server.api.auth import SessionContext, require_client, require_session, resolve_space_scope
from server.api.http_utils import json_body, result_response
from server.services import skills as skills_service


router = APIRouter(prefix="/api/v1", tags=["skills"])
admin_router = APIRouter(prefix="/admin/api", tags=["admin-skills"])


def _root(request: Request) -> str:
    return str(request.app.state.config["data_dir"])


def _cfg(request: Request) -> dict[str, Any]:
    return request.app.state.config


@router.post("/skills/search")
async def skills_search(request: Request, ctx=Depends(require_client)) -> Any:
    return result_response(skills_service.search_client(
        data_root=_root(request), ctx=ctx, body=await json_body(request)))


@router.post("/skills/read")
async def skills_read(request: Request, ctx=Depends(require_client)) -> Any:
    return result_response(skills_service.read_client(
        data_root=_root(request), ctx=ctx, body=await json_body(request)))


@router.post("/skills/list")
async def skills_list(request: Request, ctx=Depends(require_client)) -> Any:
    return result_response(skills_service.list_client(
        data_root=_root(request), ctx=ctx, body=await json_body(request)))


@admin_router.get("/spaces/{space_id}/skills")
async def admin_skills_list(request: Request, space_id: str, layer: str = "all",
                            userId: str | None = None, status: str | None = None,  # noqa: N803
                            q: str | None = None, limit: int = 50, offset: int = 0,
                            session: SessionContext = Depends(require_session)) -> Any:
    identity = resolve_space_scope(request, space_id)
    return result_response(skills_service.admin_list(
        data_root=_root(request), identity=identity,
        query={"layer": layer, "userId": userId, "status": status, "q": q,
               "limit": limit, "offset": offset}))


@admin_router.get("/spaces/{space_id}/skills/{layer}/{name}")
async def admin_skill_detail(request: Request, space_id: str, layer: str, name: str,
                             userId: str | None = None,  # noqa: N803
                             session: SessionContext = Depends(require_session)) -> Any:
    identity = resolve_space_scope(request, space_id)
    return result_response(skills_service.admin_detail(
        data_root=_root(request), identity=identity, layer=layer, name=name, user_id=userId))


@admin_router.get("/spaces/{space_id}/skills/{layer}/{name}/versions/{version}")
async def admin_skill_version(request: Request, space_id: str, layer: str, name: str,
                              version: int, userId: str | None = None,  # noqa: N803
                              session: SessionContext = Depends(require_session)) -> Any:
    identity = resolve_space_scope(request, space_id)
    return result_response(skills_service.admin_version(
        data_root=_root(request), identity=identity, layer=layer, name=name,
        version=version, user_id=userId))


@admin_router.put("/spaces/{space_id}/skills/{layer}/{name}/versions/{version}")
async def admin_skill_edit(request: Request, space_id: str, layer: str, name: str,
                           version: int, userId: str | None = None,  # noqa: N803
                           session: SessionContext = Depends(require_session)) -> Any:
    identity = resolve_space_scope(request, space_id)
    return result_response(skills_service.admin_edit(
        data_root=_root(request), identity=identity, layer=layer, name=name,
        version=version, user_id=userId, body=await json_body(request)))


@admin_router.post("/spaces/{space_id}/skills/{layer}/{name}/versions/{version}/submit")
async def admin_skill_submit(request: Request, space_id: str, layer: str, name: str,
                             version: int, userId: str | None = None,  # noqa: N803
                             session: SessionContext = Depends(require_session)) -> Any:
    identity = resolve_space_scope(request, space_id)
    return result_response(skills_service.admin_submit(
        data_root=_root(request), app_config=_cfg(request), identity=identity,
        layer=layer, name=name, version=version, user_id=userId,
        body=await json_body(request, allow_empty=True)))


@admin_router.post("/spaces/{space_id}/skills/{layer}/{name}/versions/{version}/publish")
async def admin_skill_publish(request: Request, space_id: str, layer: str, name: str,
                              version: int, userId: str | None = None,  # noqa: N803
                              session: SessionContext = Depends(require_session)) -> Any:
    identity = resolve_space_scope(request, space_id)
    return result_response(skills_service.admin_publish(
        data_root=_root(request), identity=identity, layer=layer, name=name,
        version=version, user_id=userId, body=await json_body(request, allow_empty=True)))


@admin_router.post("/spaces/{space_id}/skills/{layer}/{name}/versions/{version}/reject")
async def admin_skill_reject(request: Request, space_id: str, layer: str, name: str,
                             version: int, userId: str | None = None,  # noqa: N803
                             session: SessionContext = Depends(require_session)) -> Any:
    identity = resolve_space_scope(request, space_id)
    return result_response(skills_service.admin_reject(
        data_root=_root(request), identity=identity, layer=layer, name=name,
        version=version, user_id=userId, body=await json_body(request)))


@admin_router.post("/spaces/{space_id}/skills/{layer}/{name}/rollback")
async def admin_skill_rollback(request: Request, space_id: str, layer: str, name: str,
                               userId: str | None = None,  # noqa: N803
                               session: SessionContext = Depends(require_session)) -> Any:
    identity = resolve_space_scope(request, space_id)
    return result_response(skills_service.admin_rollback(
        data_root=_root(request), identity=identity, layer=layer, name=name,
        user_id=userId, body=await json_body(request)))


@admin_router.post("/spaces/{space_id}/skills/{layer}/{name}/archive")
async def admin_skill_archive(request: Request, space_id: str, layer: str, name: str,
                              userId: str | None = None,  # noqa: N803
                              session: SessionContext = Depends(require_session)) -> Any:
    identity = resolve_space_scope(request, space_id)
    return result_response(skills_service.admin_archive(
        data_root=_root(request), identity=identity, layer=layer, name=name,
        user_id=userId, body=await json_body(request)))


@admin_router.post("/spaces/{space_id}/skills/crystallize")
async def admin_skills_crystallize(request: Request, space_id: str,
                                   session: SessionContext = Depends(require_session)) -> Any:
    identity = resolve_space_scope(request, space_id)
    return result_response(skills_service.admin_crystallize(
        data_root=_root(request), app_config=_cfg(request), identity=identity,
        body=await json_body(request)))


@admin_router.post("/spaces/{space_id}/skills/merge")
async def admin_skills_merge(request: Request, space_id: str,
                             session: SessionContext = Depends(require_session)) -> Any:
    identity = resolve_space_scope(request, space_id)
    return result_response(skills_service.admin_merge(
        data_root=_root(request), identity=identity, body=await json_body(request)))


@admin_router.post("/spaces/{space_id}/skills/split")
async def admin_skills_split(request: Request, space_id: str,
                             session: SessionContext = Depends(require_session)) -> Any:
    identity = resolve_space_scope(request, space_id)
    return result_response(skills_service.admin_split(
        data_root=_root(request), identity=identity, body=await json_body(request)))


@admin_router.get("/spaces/{space_id}/skills/settings")
async def admin_skills_settings_get(request: Request, space_id: str,
                                    session: SessionContext = Depends(require_session)) -> Any:
    identity = resolve_space_scope(request, space_id)
    return result_response(skills_service.admin_settings_get(
        app_config=_cfg(request), identity=identity))


@admin_router.patch("/spaces/{space_id}/skills/settings")
async def admin_skills_settings_patch(request: Request, space_id: str,
                                      session: SessionContext = Depends(require_session)) -> Any:
    identity = resolve_space_scope(request, space_id)
    return result_response(skills_service.admin_settings_patch(
        data_root=_root(request), app_config=_cfg(request), identity=identity,
        body=await json_body(request)))


@admin_router.get("/spaces/{space_id}/skills/{layer}/{name}/export")
async def admin_skills_export(request: Request, space_id: str, layer: str, name: str,
                              version: int | None = None, userId: str | None = None,  # noqa: N803
                              session: SessionContext = Depends(require_session)) -> Any:
    identity = resolve_space_scope(request, space_id)
    return result_response(skills_service.admin_export(
        data_root=_root(request), identity=identity, layer=layer, name=name,
        version=version, user_id=userId))
