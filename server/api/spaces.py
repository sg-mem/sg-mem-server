"""后台空间 API：空间、成员、存储、规则、统计、回收站（薄入口）。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Request

from server.api.auth import SessionContext, require_session, require_system_admin, resolve_space_scope
from server.api.http_utils import json_body, result_response
from server.services import spaces as spaces_service


router = APIRouter(prefix="/admin/api", tags=["admin"])


def _cfg(request: Request) -> dict[str, Any]:
    return request.app.state.config


def _root(request: Request) -> str:
    return str(request.app.state.config["data_dir"])


@router.get("/spaces")
async def list_spaces(request: Request, view: str = "mine", status: str | None = None,
                      q: str | None = None, session: SessionContext = Depends(require_session)) -> Any:
    return spaces_service.list_spaces(data_root=_root(request), session=session, view=view, status=status, q=q)


@router.post("/spaces")
async def create_space(request: Request, session: SessionContext = Depends(require_session)) -> Any:
    body = await json_body(request)
    return spaces_service.create_space(data_root=_root(request), config=_cfg(request), session=session, body=body,
                                       resolve_identity=lambda sid: resolve_space_scope(request, sid))


@router.get("/spaces/{space_id}")
async def get_space(request: Request, space_id: str, session: SessionContext = Depends(require_session)) -> Any:
    identity = resolve_space_scope(request, space_id)
    return spaces_service.get_space(data_root=_root(request), config=_cfg(request), identity=identity)


@router.patch("/spaces/{space_id}")
async def patch_space(request: Request, space_id: str, session: SessionContext = Depends(require_session)) -> Any:
    identity = resolve_space_scope(request, space_id)
    body = await json_body(request)
    return spaces_service.patch_space(data_root=_root(request), config=_cfg(request), session=session,
                                      identity=identity, body=body,
                                      resolve_identity=lambda sid: resolve_space_scope(request, sid))


@router.delete("/spaces/{space_id}")
async def delete_space(request: Request, space_id: str, session: SessionContext = Depends(require_session)) -> Any:
    identity = resolve_space_scope(request, space_id)
    body = await json_body(request, allow_empty=True)
    return spaces_service.delete_space(data_root=_root(request), config=_cfg(request), session=session,
                                       identity=identity, body=body)


@router.get("/spaces/{space_id}/members")
async def list_members(request: Request, space_id: str, session: SessionContext = Depends(require_session)) -> Any:
    resolve_space_scope(request, space_id)
    return spaces_service.list_members(data_root=_root(request), space_id=space_id)


@router.post("/spaces/{space_id}/members")
async def add_member(request: Request, space_id: str, session: SessionContext = Depends(require_session)) -> Any:
    identity = resolve_space_scope(request, space_id)
    return spaces_service.add_member(data_root=_root(request), config=_cfg(request),
                                     session=session, identity=identity,
                                     body=await json_body(request))


@router.patch("/spaces/{space_id}/members/{user_id}")
async def patch_member(request: Request, space_id: str, user_id: str, session: SessionContext = Depends(require_session)) -> Any:
    identity = resolve_space_scope(request, space_id)
    return spaces_service.patch_member(data_root=_root(request), session=session, identity=identity, user_id=user_id, body=await json_body(request))


@router.delete("/spaces/{space_id}/members/{user_id}")
async def remove_member(request: Request, space_id: str, user_id: str, session: SessionContext = Depends(require_session)) -> Any:
    identity = resolve_space_scope(request, space_id)
    return spaces_service.remove_member(data_root=_root(request), session=session, identity=identity, user_id=user_id)


@router.post("/spaces/{space_id}/transfer")
async def transfer_owner(request: Request, space_id: str, session: SessionContext = Depends(require_session)) -> Any:
    identity = resolve_space_scope(request, space_id)
    return spaces_service.transfer_owner(data_root=_root(request), session=session, identity=identity, body=await json_body(request))


@router.get("/spaces/{space_id}/providers")
async def get_space_providers(request: Request, space_id: str, session: SessionContext = Depends(require_session)) -> Any:
    identity = resolve_space_scope(request, space_id)
    return spaces_service.get_providers(config=_cfg(request), identity=identity)


@router.put("/spaces/{space_id}/providers/policy")
async def put_provider_policy(request: Request, space_id: str, session: SessionContext = Depends(require_system_admin)) -> Any:
    identity = resolve_space_scope(request, space_id)
    return spaces_service.put_provider_policy(data_root=_root(request), config=_cfg(request), session=session,
                                              identity=identity, body=await json_body(request))


@router.patch("/spaces/{space_id}/providers/active")
async def patch_provider_active(request: Request, space_id: str, session: SessionContext = Depends(require_session)) -> Any:
    identity = resolve_space_scope(request, space_id)
    return spaces_service.patch_provider_active(data_root=_root(request), config=_cfg(request), session=session,
                                                identity=identity, body=await json_body(request))


@router.post("/spaces/{space_id}/distill")
async def run_distill(request: Request, space_id: str, session: SessionContext = Depends(require_session)) -> Any:
    identity = resolve_space_scope(request, space_id)
    return spaces_service.run_distill(data_root=_root(request), config=_cfg(request), session=session,
                                      identity=identity, body=await json_body(request, allow_empty=True))


@router.get("/spaces/{space_id}/distill/drafts")
async def list_distill_drafts(request: Request, space_id: str, status: str | None = None,
                              session: SessionContext = Depends(require_session)) -> Any:
    identity = resolve_space_scope(request, space_id)
    return spaces_service.list_distill_drafts(config=_cfg(request), identity=identity, status=status)


@router.post("/spaces/{space_id}/distill/drafts/approve")
async def approve_draft(request: Request, space_id: str, session: SessionContext = Depends(require_session)) -> Any:
    identity = resolve_space_scope(request, space_id)
    return spaces_service.approve_distill_draft(data_root=_root(request), session=session, identity=identity, body=await json_body(request))


@router.post("/spaces/{space_id}/distill/drafts/reject")
async def reject_draft(request: Request, space_id: str, session: SessionContext = Depends(require_session)) -> Any:
    identity = resolve_space_scope(request, space_id)
    return spaces_service.reject_distill_draft(data_root=_root(request), session=session, identity=identity, body=await json_body(request))


@router.get("/spaces/{space_id}/distill/settings")
async def get_distill_settings(request: Request, space_id: str, session: SessionContext = Depends(require_session)) -> Any:
    identity = resolve_space_scope(request, space_id)
    return spaces_service.get_distill_settings(config=_cfg(request), identity=identity)


@router.patch("/spaces/{space_id}/distill/settings")
async def patch_distill_settings(request: Request, space_id: str, session: SessionContext = Depends(require_session)) -> Any:
    identity = resolve_space_scope(request, space_id)
    return spaces_service.patch_distill_settings(data_root=_root(request), config=_cfg(request), session=session,
                                                 identity=identity, body=await json_body(request))


@router.get("/spaces/{space_id}/stats")
async def space_stats(request: Request, space_id: str, session: SessionContext = Depends(require_session)) -> Any:
    identity = resolve_space_scope(request, space_id)
    return spaces_service.space_stats(data_root=_root(request), identity=identity)


@router.get("/spaces/{space_id}/soul")
async def get_space_soul(request: Request, space_id: str, layer: str = "self", userId: str | None = None,
                         session: SessionContext = Depends(require_session)) -> Any:
    identity = resolve_space_scope(request, space_id)
    return spaces_service.get_soul(data_root=_root(request), identity=identity, layer=layer, user_id=userId)


@router.put("/spaces/{space_id}/soul")
async def put_space_soul(request: Request, space_id: str, session: SessionContext = Depends(require_session)) -> Any:
    identity = resolve_space_scope(request, space_id)
    return result_response(spaces_service.put_soul(data_root=_root(request), config=_cfg(request), session=session,
                                                   identity=identity, body=await json_body(request)))


@router.get("/spaces/{space_id}/soul/history")
async def get_soul_history(request: Request, space_id: str, layer: str = "self", userId: str | None = None,
                           session: SessionContext = Depends(require_session)) -> Any:
    identity = resolve_space_scope(request, space_id)
    return spaces_service.soul_history(data_root=_root(request), identity=identity, layer=layer, user_id=userId)


@router.get("/spaces/{space_id}/soul/history/{name}")
async def get_soul_version(request: Request, space_id: str, name: str, layer: str = "self", userId: str | None = None,
                           session: SessionContext = Depends(require_session)) -> Any:
    identity = resolve_space_scope(request, space_id)
    return spaces_service.soul_version(data_root=_root(request), identity=identity, name=name, layer=layer, user_id=userId)


@router.post("/spaces/{space_id}/soul/rollback")
async def rollback_soul(request: Request, space_id: str, session: SessionContext = Depends(require_session)) -> Any:
    identity = resolve_space_scope(request, space_id)
    return result_response(spaces_service.soul_rollback(data_root=_root(request), session=session, identity=identity, body=await json_body(request)))


@router.get("/spaces/{space_id}/rules")
async def list_rules(request: Request, space_id: str, session: SessionContext = Depends(require_session)) -> Any:
    identity = resolve_space_scope(request, space_id)
    return spaces_service.list_rules(identity=identity)


@router.get("/spaces/{space_id}/rules/{name}")
async def get_rule(request: Request, space_id: str, name: str, session: SessionContext = Depends(require_session)) -> Any:
    identity = resolve_space_scope(request, space_id)
    return spaces_service.get_rule(identity=identity, name=name)


@router.put("/spaces/{space_id}/rules/{name}")
async def put_rule(request: Request, space_id: str, name: str, session: SessionContext = Depends(require_session)) -> Any:
    identity = resolve_space_scope(request, space_id)
    return spaces_service.put_rule(data_root=_root(request), session=session, identity=identity, name=name, body=await json_body(request))


@router.get("/spaces/{space_id}/rules/{name}/history")
async def rule_history(request: Request, space_id: str, name: str, session: SessionContext = Depends(require_session)) -> Any:
    identity = resolve_space_scope(request, space_id)
    return spaces_service.rule_history(data_root=_root(request), identity=identity, name=name)


@router.get("/spaces/{space_id}/backups")
async def list_space_backups(request: Request, space_id: str,
                             session: SessionContext = Depends(require_session)) -> Any:
    identity = resolve_space_scope(request, space_id)
    return spaces_service.list_space_backups(data_root=_root(request), identity=identity,
                                             config=_cfg(request))


@router.post("/spaces/{space_id}/backups")
async def create_space_backup(request: Request, space_id: str,
                              session: SessionContext = Depends(require_session)) -> Any:
    identity = resolve_space_scope(request, space_id)
    return spaces_service.create_space_backup(data_root=_root(request), identity=identity,
                                              config=_cfg(request))


@router.post("/spaces/{space_id}/backups/{name}/restore")
async def restore_space_backup(request: Request, space_id: str, name: str,
                               session: SessionContext = Depends(require_session)) -> Any:
    identity = resolve_space_scope(request, space_id)
    return spaces_service.restore_space_backup(data_root=_root(request), identity=identity,
                                               name=name,
                                               body=await json_body(request, allow_empty=True))


@router.post("/spaces/{space_id}/captures")
async def list_captures(request: Request, space_id: str,
                        session: SessionContext = Depends(require_session)) -> Any:
    identity = resolve_space_scope(request, space_id)
    return spaces_service.list_captures(data_root=_root(request), identity=identity,
                                        body=await json_body(request, allow_empty=True))


@router.get("/trash")
async def list_trash(request: Request, session: SessionContext = Depends(require_system_admin)) -> Any:
    return spaces_service.list_trash(data_root=_root(request), config=_cfg(request))


@router.post("/trash/{space_id}/restore")
async def restore_trash(request: Request, space_id: str, session: SessionContext = Depends(require_system_admin)) -> Any:
    return spaces_service.restore_trash(data_root=_root(request), config=_cfg(request), session=session, space_id=space_id)


@router.post("/trash/{space_id}/purge")
async def purge_trash(request: Request, space_id: str, session: SessionContext = Depends(require_system_admin)) -> Any:
    return spaces_service.purge_trash(data_root=_root(request), config=_cfg(request), session=session, space_id=space_id,
                                      body=await json_body(request, allow_empty=True))


@router.post("/spaces/{space_id}/storage/validate")
async def validate_storage(request: Request, space_id: str, session: SessionContext = Depends(require_system_admin)) -> Any:
    return spaces_service.validate_storage(data_root=_root(request), space_id=space_id, body=await json_body(request))


@router.post("/spaces/{space_id}/storage/migrate")
async def migrate_storage(request: Request, space_id: str, session: SessionContext = Depends(require_system_admin)) -> Any:
    return spaces_service.migrate_storage(data_root=_root(request), config=_cfg(request), session=session, space_id=space_id, body=await json_body(request))
