"""空间成员：增删改与所有权转移。"""

from __future__ import annotations

from typing import Any

from server.core.errors import ApiError, forbidden, invalid_argument, not_found, space_not_found
from server.repositories import db

from .audit import audit
from .common import force_memory_access, iso_now
from .rows import _get_user_row, _member_view
from .types import SPACE_ROLES


def member_of(data_root: str, space_id: str, user_id: str) -> dict[str, Any] | None:
    with db.connection(data_root) as conn:
        row = conn.execute(
            "SELECT * FROM space_members WHERE space_id = ? AND user_id = ?",
            (space_id, user_id)).fetchone()
        return _member_view(row) if row else None


def list_members(data_root: str, space_id: str) -> list[dict[str, Any]]:
    with db.connection(data_root) as conn:
        rows = conn.execute(
            "SELECT m.*, u.name, u.nickname, u.role AS user_role, u.status AS user_status "
            "FROM space_members m JOIN users u ON u.id = m.user_id "
            "WHERE m.space_id = ? ORDER BY CASE m.role "
            "WHEN 'owner' THEN 0 WHEN 'admin' THEN 1 WHEN 'writer' THEN 2 ELSE 3 END, u.name",
            (space_id,)).fetchall()
        result = []
        for row in rows:
            view = _member_view(row)
            view["name"] = row["name"]
            view["nickname"] = row["nickname"] or row["name"]
            view["userRole"] = row["user_role"]
            view["disabled"] = row["user_status"] != "active"
            result.append(view)
        return result


def add_member(data_root: str, space_id: str, user_id: str, role: str = "writer",
               memory_access: str | None = None, invited_by: str | None = None) -> dict[str, Any]:
    if role not in SPACE_ROLES:
        raise invalid_argument(f"role 只能是 {'/'.join(SPACE_ROLES)}")
    if role == "owner":
        raise forbidden("不能直接添加 owner；请先加为成员再转移所有权")
    access = force_memory_access(role, memory_access)
    with db.write_tx(data_root) as conn:
        if conn.execute("SELECT 1 FROM spaces WHERE id = ?", (space_id,)).fetchone() is None:
            raise space_not_found()
        if _get_user_row(conn, user_id) is None:
            raise not_found(f"用户不存在：{user_id}")
        if conn.execute("SELECT 1 FROM space_members WHERE space_id=? AND user_id=?",
                        (space_id, user_id)).fetchone():
            raise ApiError("conflict", "该用户已是空间成员")
        conn.execute(
            "INSERT INTO space_members(space_id, user_id, role, memory_access, joined_at, invited_by) "
            "VALUES(?,?,?,?,?,?)",
            (space_id, user_id, role, access, iso_now(), invited_by))
        conn.execute("UPDATE spaces SET updated_at = ? WHERE id = ?", (iso_now(), space_id))
    audit(data_root, actor_kind="admin_session", actor_user_id=invited_by,
          space_id=space_id, action="member.add", target=user_id,
          detail={"role": role, "memoryAccess": access})
    return {"ok": True, "userId": user_id, "spaceId": space_id,
            "role": role, "memoryAccess": access}


def update_member(data_root: str, space_id: str, user_id: str, *,
                  role: str | None = None, memory_access: str | None = None,
                  actor_user_id: str | None = None) -> dict[str, Any]:
    with db.write_tx(data_root) as conn:
        row = conn.execute("SELECT * FROM space_members WHERE space_id=? AND user_id=?",
                           (space_id, user_id)).fetchone()
        if row is None:
            raise not_found("成员不存在")
        if row["role"] == "owner" and role is not None and role != "owner":
            raise forbidden("不能直接改 owner 的角色；请使用转移所有权")
        next_role = role if role is not None else row["role"]
        if next_role not in SPACE_ROLES:
            raise invalid_argument(f"role 只能是 {'/'.join(SPACE_ROLES)}")
        if next_role == "owner":
            raise forbidden("转移所有权请用 transfer 接口")
        next_access = force_memory_access(next_role, memory_access)
        conn.execute("UPDATE space_members SET role=?, memory_access=? WHERE space_id=? AND user_id=?",
                     (next_role, next_access, space_id, user_id))
        conn.execute("UPDATE spaces SET updated_at = ? WHERE id = ?", (iso_now(), space_id))
    audit(data_root, actor_kind="admin_session", actor_user_id=actor_user_id,
          space_id=space_id, action="member.update", target=user_id,
          detail={"role": next_role, "memoryAccess": next_access})
    return {"ok": True, "userId": user_id, "role": next_role, "memoryAccess": next_access}


def remove_member(data_root: str, space_id: str, user_id: str, *,
                  actor_user_id: str | None = None) -> dict[str, Any]:
    with db.write_tx(data_root) as conn:
        row = conn.execute("SELECT * FROM space_members WHERE space_id=? AND user_id=?",
                           (space_id, user_id)).fetchone()
        if row is None:
            raise not_found("成员不存在")
        if row["role"] == "owner":
            raise forbidden("不能移除空间 owner；请先转移所有权")
        conn.execute("DELETE FROM space_members WHERE space_id=? AND user_id=?",
                     (space_id, user_id))
        conn.execute(
            "DELETE FROM api_key_grants WHERE space_id = ? AND key_id IN "
            "(SELECT id FROM api_keys WHERE owner_user_id = ?)",
            (space_id, user_id))
    audit(data_root, actor_kind="admin_session", actor_user_id=actor_user_id,
          space_id=space_id, action="member.remove", target=user_id)
    return {"ok": True, "userId": user_id}


def transfer_owner(data_root: str, space_id: str, new_owner_id: str, *,
                   actor_user_id: str | None = None) -> dict[str, Any]:
    with db.write_tx(data_root) as conn:
        space = conn.execute("SELECT * FROM spaces WHERE id = ?", (space_id,)).fetchone()
        if space is None:
            raise space_not_found()
        member = conn.execute("SELECT * FROM space_members WHERE space_id=? AND user_id=?",
                              (space_id, new_owner_id)).fetchone()
        if member is None:
            raise not_found("目标用户不是空间成员")
        old_owner = space["owner_user_id"]
        conn.execute("UPDATE spaces SET owner_user_id=?, updated_at=? WHERE id=?",
                     (new_owner_id, iso_now(), space_id))
        conn.execute("UPDATE space_members SET role='owner', memory_access='all' "
                     "WHERE space_id=? AND user_id=?", (space_id, new_owner_id))
        conn.execute("UPDATE space_members SET role='admin', memory_access='all' "
                     "WHERE space_id=? AND user_id=?", (space_id, old_owner))
    audit(data_root, actor_kind="admin_session", actor_user_id=actor_user_id,
          space_id=space_id, action="space.transfer", target=new_owner_id)
    return {"ok": True, "spaceId": space_id, "ownerUserId": new_owner_id}
