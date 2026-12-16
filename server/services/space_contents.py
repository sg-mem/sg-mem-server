"""空间内容浏览用例：真实文件 / 虚拟文件（个人视角）/ 数据库快照。"""

from __future__ import annotations

from typing import Any

from server.core.errors import forbidden, not_found
from server.domain import access
from server.repositories import registry
from server.repositories import space_contents as store


def require_manager(identity: access.SpaceIdentity) -> None:
    if not identity.is_manager:
        raise forbidden("需要空间 owner/admin 权限才能查看空间真实文件与数据库内容")


def _target_identity(data_root: str, current: access.SpaceIdentity,
                     user_id: str | None) -> access.SpaceIdentity:
    """解析「个人视角」的目标成员身份；默认当前登录用户。

    当前用户只能看自己的视角；owner/admin（含系统管理员）可以切换成员查看其真实可见范围。
    目标身份按该成员自己的 role/memoryAccess 构造，不继承管理员权限。
    """
    target_id = str(user_id or "").strip() or current.user_id
    if target_id == current.user_id:
        return current
    if not current.is_manager:
        raise forbidden("只能查看自己的个人视角；切换成员需要空间 owner/admin 权限")
    member = registry.member_of(data_root, current.space_id, target_id)
    if member is None:
        raise not_found("成员不存在或不在当前空间")
    user = registry.get_user(data_root, target_id)
    if user is None:
        raise not_found("成员不存在")
    identity = access.build_identity(
        user_id=target_id, user_name=str(user.get("name") or target_id),
        space=current.space or {}, space_dir=current.space_dir,
        role=str(member.get("role") or "reader"),
        memory_access=str(member.get("memoryAccess") or "self"),
        permission="read", is_system_admin=False, kind="session",
        member_ids=[item["userId"] for item in registry.list_members(data_root, current.space_id)],
    )
    identity.user = user
    return identity


def _target_view(data_root: str, target: access.SpaceIdentity) -> dict[str, Any]:
    """个人视角的目标成员信息，带可修改的昵称（显示用）与不可修改的用户名。"""
    view = target.public_view()
    user = registry.get_user(data_root, target.user_id) or {}
    view["nickname"] = str(user.get("nickname") or user.get("name") or target.user_name)
    return view


def real_files(*, identity: access.SpaceIdentity, path: str = "",
               limit: int = store.DEFAULT_TREE_LIMIT) -> dict[str, Any]:
    require_manager(identity)
    result = store.real_tree(identity.space_dir, prefix=path, limit=limit)
    return {"ok": True, "spaceId": identity.space_id, "scope": "real", **result}


def real_file_content(*, identity: access.SpaceIdentity, path: str) -> dict[str, Any]:
    require_manager(identity)
    result = store.read_real_file(identity.space_dir, path)
    return {"ok": True, "spaceId": identity.space_id, "scope": "real", **result}


def virtual_files(*, data_root: str, identity: access.SpaceIdentity,
                  body: dict[str, Any] | None = None,
                  limit: int = store.DEFAULT_TREE_LIMIT) -> dict[str, Any]:
    target = _target_identity(data_root, identity, (body or {}).get("userId"))
    libraries = access.libraries(target.space_dir, target)
    result = store.library_tree(target.space_dir, libraries, limit=limit)
    return {
        "ok": True,
        "spaceId": identity.space_id,
        "scope": "virtual",
        "targetUser": _target_view(data_root, target),
        "libraries": [{
            "prefix": library.get("prefix"),
            "layer": library.get("layer"),
            "author": library.get("author"),
            "authorName": library.get("authorName"),
            "writable": library.get("writable"),
        } for library in libraries],
        **result,
    }


def virtual_file_content(*, data_root: str, identity: access.SpaceIdentity,
                         body: dict[str, Any] | None = None) -> dict[str, Any]:
    payload = body or {}
    target = _target_identity(data_root, identity, payload.get("userId"))
    libraries = access.libraries(target.space_dir, target)
    result = store.read_library_file(target.space_dir, libraries, str(payload.get("path") or ""))
    return {
        "ok": True,
        "spaceId": identity.space_id,
        "scope": "virtual",
        "targetUser": _target_view(data_root, target),
        **result,
    }


def database_contents(*, data_root: str, identity: access.SpaceIdentity,
                      limit: int = store.DEFAULT_DB_ROWS) -> dict[str, Any]:
    require_manager(identity)
    result = store.space_database(data_root, identity.space_id, limit=limit)
    result["ok"] = True
    return result
