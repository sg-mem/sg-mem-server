"""空间权限：可见层、条目授权、读写范围。

模型（详见规划 v1.12）：

- 记忆分两层：``self`` = ``user/<uid>/``，``space`` = ``public/``；
- ``memory_access=self``：读自己的 self + public；``=all``：再加其他成员 self（只读）；
- 写永远只写自己的 self + public（writer+）；owner/admin 可**代删**他人 self（写审计）；
- 一切「看不到」统一 404，不泄露存在性；已知空间权限不足 403。
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Any

from server.core.errors import ApiError, entry_not_found, forbidden
from server.repositories import memory_store
from server.repositories.registry import ADMIN_ROLES, role_can_write


HIDDEN = "entry_not_found"


@dataclass
class SpaceIdentity:
    user_id: str
    user_name: str
    space_id: str
    space_dir: str
    role: str
    memory_access: str
    can_write: bool
    is_system_admin: bool = False
    kind: str = "session"
    key_id: str | None = None
    permission: str = "read"
    grants: dict[str, str] = field(default_factory=dict)
    space: dict[str, Any] | None = None
    user: dict[str, Any] | None = None
    member_ids: list[str] = field(default_factory=list)

    @property
    def is_manager(self) -> bool:
        return self.is_system_admin or self.role in ADMIN_ROLES

    def public_view(self) -> dict[str, Any]:
        return {
            "userId": self.user_id,
            "name": self.user_name,
            "spaceId": self.space_id,
            "spaceName": (self.space or {}).get("name"),
            "role": self.role,
            "memoryAccess": self.memory_access,
            "canWrite": self.can_write,
            "isSystemAdmin": self.is_system_admin,
            "kind": self.kind,
        }


def build_identity(*, user_id: str, user_name: str, space: dict[str, Any], space_dir: str,
                   role: str, memory_access: str, permission: str,
                   is_system_admin: bool = False, kind: str = "session",
                   key_id: str | None = None,
                   grants: dict[str, str] | None = None,
                   member_ids: list[str] | None = None) -> SpaceIdentity:
    can_write = (permission == "write") and (is_system_admin or role_can_write(role))
    access = "all" if is_system_admin or role in ADMIN_ROLES else memory_access
    return SpaceIdentity(user_id=user_id, user_name=user_name, space_id=space["id"],
                         space_dir=space_dir, role=role, memory_access=access,
                         can_write=can_write, is_system_admin=is_system_admin,
                         kind=kind, key_id=key_id, permission=permission,
                         grants=grants or {}, space=space,
                         member_ids=list(member_ids or []))


def _member_names(space_dir: str) -> list[str]:
    directory = os.path.join(space_dir, "user")
    try:
        return sorted(name for name in os.listdir(directory)
                      if os.path.isdir(os.path.join(directory, name)))
    except FileNotFoundError:
        return []


def visible_user_ids(space_dir: str, identity: SpaceIdentity) -> list[str]:
    """可见的成员 user id（不含 public）。以当前成员表为准，目录只作兜底。"""
    ids = [identity.user_id]
    if identity.is_manager or identity.memory_access == "all":
        candidates = identity.member_ids or _member_names(space_dir)
        for name in candidates:
            if name not in ids:
                ids.append(name)
    return ids


def libraries(space_dir: str, identity: SpaceIdentity) -> list[dict[str, Any]]:
    """当前身份可见的 library 列表；扫描只取这些目录。"""
    result: list[dict[str, Any]] = []
    for user_id in visible_user_ids(space_dir, identity):
        writable = identity.can_write and user_id == identity.user_id
        result.append({
            "prefix": f"user/{user_id}",
            "base": memory_store.member_dir(space_dir, user_id),
            "layer": memory_store.LAYER_SELF,
            "author": user_id,
            "authorName": identity.user_name if user_id == identity.user_id else None,
            "writable": writable,
        })
    result.append({
        "prefix": "public",
        "base": memory_store.public_dir(space_dir),
        "layer": memory_store.LAYER_SPACE,
        "author": None,
        "authorName": None,
        "writable": identity.can_write,
    })
    return result


def _entry_author(entry: dict[str, Any]) -> str:
    return str(entry.get("author") or "")


def _entry_layer(entry: dict[str, Any]) -> str:
    return str(entry.get("layer") or "")


def can_read(identity: SpaceIdentity, entry: dict[str, Any]) -> bool:
    layer = _entry_layer(entry)
    if layer == memory_store.LAYER_SPACE:
        # 未发布的蒸馏产物只对 owner/admin 可见（审批用）。
        if (entry.get("reviewStatus") in memory_store.UNPUBLISHED_STATUS
                and not identity.is_manager):
            return False
        return True
    if _entry_author(entry) == identity.user_id:
        return True
    return identity.is_manager or identity.memory_access == "all"


def can_write_entry(identity: SpaceIdentity, entry: dict[str, Any]) -> bool:
    if not identity.can_write:
        return False
    layer = _entry_layer(entry)
    if layer == memory_store.LAYER_SPACE:
        return True
    return _entry_author(entry) == identity.user_id


def can_delete_entry(identity: SpaceIdentity, entry: dict[str, Any]) -> bool:
    if str(entry.get("type") or "") == "decision":
        return False
    if can_write_entry(identity, entry):
        return True
    # owner/admin 允许代删他人 self 层（写审计），但不代写/代改。
    return (_entry_layer(entry) == memory_store.LAYER_SELF
            and identity.is_manager
            and _entry_author(entry) != identity.user_id)


def can_share_entry(identity: SpaceIdentity, entry: dict[str, Any]) -> bool:
    if _entry_layer(entry) != memory_store.LAYER_SELF:
        return False
    return identity.can_write and (_entry_author(entry) == identity.user_id or identity.is_manager)


def entry_visible(identity: SpaceIdentity, entry: dict[str, Any]) -> bool:
    return can_read(identity, entry)


def filter_entries(identity: SpaceIdentity, entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [entry for entry in entries if can_read(identity, entry)]


def annotate(identity: SpaceIdentity, entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    for entry in entries:
        entry["readOnly"] = not can_write_entry(identity, entry)
        entry["canDelete"] = can_delete_entry(identity, entry)
        entry["canShare"] = can_share_entry(identity, entry)
    return entries


def authorize_entry(identity: SpaceIdentity, entry: dict[str, Any], action: str) -> None:
    if action == "read":
        if not can_read(identity, entry):
            raise entry_not_found()
        return
    if action in ("write", "edit"):
        if not can_read(identity, entry):
            raise entry_not_found()
        if not can_write_entry(identity, entry):
            raise forbidden("只能修改自己的个人层或空间共享层")
        return
    if action == "delete":
        if not can_read(identity, entry):
            raise entry_not_found()
        if not can_delete_entry(identity, entry):
            if str(entry.get("type") or "") == "decision":
                raise forbidden("决策记录是审计证据，不能删除")
            raise forbidden("无权删除这条记忆")
        return
    if action == "share":
        if not can_read(identity, entry):
            raise entry_not_found()
        if not can_share_entry(identity, entry):
            raise forbidden("只有作者本人或空间 owner/admin 能共享这条记忆")
        return
    raise ApiError(HIDDEN, "未知操作")


def get_visible_entry(space_dir: str, identity: SpaceIdentity, uri: str,
                      action: str = "read") -> dict[str, Any]:
    entry = memory_store.read_entry(space_dir, uri)
    if entry is None:
        raise entry_not_found()
    # 只允许可见 library 内的 uri，避免通过更深路径访问他人层。
    author = str(entry.get("author") or "")
    if entry["layer"] == memory_store.LAYER_SELF and author != identity.user_id:
        if not (identity.is_manager or identity.memory_access == "all"):
            raise entry_not_found()
        if (identity.member_ids and author not in identity.member_ids
                and not identity.is_system_admin):
            # 已移除成员的个人层不再可见（目录可能还在，但不是当前成员）。
            raise entry_not_found()
    authorize_entry(identity, entry, action)
    return entry


def require_write(identity: SpaceIdentity) -> None:
    if not identity.can_write:
        raise forbidden("当前凭证是只读，或你在该空间没有写权限")


def write_layer(identity: SpaceIdentity, layer: str | None) -> str:
    value = str(layer or memory_store.LAYER_SELF).strip().lower()
    if value not in (memory_store.LAYER_SELF, memory_store.LAYER_SPACE):
        raise ApiError("invalid_argument", "layer 只能是 self 或 space")
    if value == memory_store.LAYER_SPACE and not identity.can_write:
        raise forbidden("没有写空间共享层的权限")
    return value
