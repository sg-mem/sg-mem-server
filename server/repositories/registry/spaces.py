"""空间生命周期：创建、列表、改名、回收站、彻底删除。"""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from server.core.errors import ApiError, invalid_argument, not_found, space_not_found
from server.repositories import db

from .audit import audit
from .common import iso_now, new_space_id
from .rows import _get_user_row, _space_view
from .types import ADMIN_ROLES


def _create_space_tx(conn: sqlite3.Connection, *, owner_id: str, name: str,
                     settings: dict[str, Any] | None = None,
                     storage_mode: str = "managed", storage_path: str | None = None,
                     provider_policy: dict[str, Any] | None = None,
                     is_initial: bool = False) -> dict[str, Any]:
    name = str(name or "").strip()
    if not name:
        raise invalid_argument("空间名不能为空")
    if len(name) > 80:
        raise invalid_argument("空间名不能超过 80 字")
    if _get_user_row(conn, owner_id) is None:
        raise not_found(f"用户不存在：{owner_id}")
    space_id = new_space_id()
    mode = "custom" if storage_mode == "custom" else "managed"
    rel = str(storage_path or (f"spaces/{space_id}" if mode == "managed" else "")).strip()
    if mode == "managed":
        rel = f"spaces/{space_id}"
    elif not rel:
        raise ApiError("invalid_storage_path", "自定义空间必须提供 storage_path")
    now = iso_now()
    conn.execute(
        "INSERT INTO spaces(id, name, owner_user_id, status, storage_mode, storage_path, "
        "settings_json, provider_policy_json, created_at, updated_at) "
        "VALUES(?,?,?, 'active', ?, ?, ?, ?, ?, ?)",
        (space_id, name, owner_id, mode, rel,
         json.dumps(settings or {}, ensure_ascii=False),
         json.dumps(provider_policy or {}, ensure_ascii=False), now, now),
    )
    conn.execute(
        "INSERT INTO space_members(space_id, user_id, role, memory_access, joined_at, invited_by) "
        "VALUES(?,?, 'owner', 'all', ?, NULL)",
        (space_id, owner_id, now),
    )
    row = conn.execute("SELECT * FROM spaces WHERE id = ?", (space_id,)).fetchone()
    return _space_view(row)


def create_space(data_root: str, owner_id: str, name: str, *,
                 settings: dict[str, Any] | None = None,
                 provider_policy: dict[str, Any] | None = None,
                 max_per_user: int = 0,
                 actor_user_id: str | None = None) -> dict[str, Any]:
    with db.write_tx(data_root) as conn:
        if max_per_user and max_per_user > 0:
            count = conn.execute(
                "SELECT COUNT(*) AS n FROM spaces WHERE owner_user_id = ? AND status <> 'trashed'",
                (owner_id,)).fetchone()["n"]
            if count >= max_per_user:
                raise ApiError("space_limit_reached", f"每个用户最多创建 {max_per_user} 个空间")
        space = _create_space_tx(conn, owner_id=owner_id, name=name, settings=settings,
                                 provider_policy=provider_policy)
    audit(data_root, actor_kind="admin_session", actor_user_id=actor_user_id or owner_id,
          space_id=space["id"], action="space.create", target=space["id"])
    return space


def all_spaces(data_root: str) -> list[dict[str, Any]]:
    """全部空间（含回收站），用于路径重叠校验。"""
    with db.connection(data_root) as conn:
        rows = conn.execute("SELECT * FROM spaces ORDER BY created_at").fetchall()
        return [_space_view(row) for row in rows]


def get_space(data_root: str, space_id: str) -> dict[str, Any] | None:
    with db.connection(data_root) as conn:
        row = conn.execute("SELECT * FROM spaces WHERE id = ?", (space_id,)).fetchone()
        return _space_view(row) if row else None


def list_spaces(data_root: str, *, user_id: str | None = None, view: str = "mine",
                status: str | None = None, q: str | None = None) -> list[dict[str, Any]]:
    with db.connection(data_root) as conn:
        params: list[Any] = []
        sql = ("SELECT s.*, m.role AS member_role, m.memory_access AS member_access, "
               "u.name AS owner_username, "
               "COALESCE(NULLIF(u.nickname, ''), u.name) AS owner_name FROM spaces s "
               "JOIN users u ON u.id = s.owner_user_id ")
        if view == "all" and user_id is None:
            sql += "LEFT JOIN space_members m ON m.space_id = s.id AND 1=0 "
        elif view == "all":
            sql += ("LEFT JOIN space_members m ON m.space_id = s.id AND m.user_id = ? ")
            params.append(user_id)
        else:
            sql += "JOIN space_members m ON m.space_id = s.id AND m.user_id = ? "
            params.append(user_id)
        if status:
            sql += "WHERE s.status = ? "
            params.append(status)
        else:
            sql += "WHERE s.status <> 'trashed' "
        if q:
            sql += "AND s.name LIKE ? "
            params.append(f"%{q}%")
        sql += "ORDER BY s.updated_at DESC"
        rows = conn.execute(sql, params).fetchall()
        result = []
        for row in rows:
            view_row = _space_view(row)
            view_row["ownerName"] = row["owner_name"]
            view_row["ownerUsername"] = row["owner_username"]
            view_row["role"] = row["member_role"] if "member_role" in row.keys() else None
            memory_access = row["member_access"] if "member_access" in row.keys() else None
            if view_row["role"] in ADMIN_ROLES:
                memory_access = "all"
            view_row["memoryAccess"] = memory_access
            result.append(view_row)
        return result


def update_space(data_root: str, space_id: str, *, name: str | None = None,
                 settings: dict[str, Any] | None = None,
                 provider_policy: dict[str, Any] | None = None,
                 status: str | None = None,
                 storage_mode: str | None = None,
                 storage_path: str | None = None,
                 actor_user_id: str | None = None,
                 action: str = "space.update") -> dict[str, Any]:
    with db.write_tx(data_root) as conn:
        row = conn.execute("SELECT * FROM spaces WHERE id = ?", (space_id,)).fetchone()
        if row is None:
            raise space_not_found()
        fields: list[str] = []
        params: list[Any] = []
        if name is not None:
            clean = str(name).strip()
            if not clean:
                raise invalid_argument("空间名不能为空")
            fields.append("name = ?")
            params.append(clean)
        if settings is not None:
            fields.append("settings_json = ?")
            params.append(json.dumps(settings, ensure_ascii=False))
        if provider_policy is not None:
            fields.append("provider_policy_json = ?")
            params.append(json.dumps(provider_policy, ensure_ascii=False))
        if status is not None:
            if status not in ("active", "archived", "migrating", "trashed"):
                raise invalid_argument("status 非法")
            fields.append("status = ?")
            params.append(status)
        if storage_mode is not None:
            if storage_mode not in ("managed", "custom"):
                raise invalid_argument("storageMode 只能是 managed/custom")
            fields.append("storage_mode = ?")
            params.append(storage_mode)
        if storage_path is not None:
            fields.append("storage_path = ?")
            params.append(str(storage_path))
        fields.append("updated_at = ?")
        params.append(iso_now())
        params.append(space_id)
        conn.execute(f"UPDATE spaces SET {', '.join(fields)} WHERE id = ?", params)
        row = conn.execute("SELECT * FROM spaces WHERE id = ?", (space_id,)).fetchone()
        result = _space_view(row)
    audit(data_root, actor_kind="admin_session", actor_user_id=actor_user_id,
          space_id=space_id, action=action, target=space_id)
    return result


def mark_trashed(data_root: str, space_id: str, *, from_path: str,
                 to_path: str | None = None,
                 actor_user_id: str | None = None) -> dict[str, Any]:
    with db.write_tx(data_root) as conn:
        row = conn.execute("SELECT * FROM spaces WHERE id = ?", (space_id,)).fetchone()
        if row is None:
            raise space_not_found()
        if row["status"] == "trashed":
            raise ApiError("conflict", "空间已在回收站")
        conn.execute(
            "UPDATE spaces SET status='trashed', trashed_at=?, trashed_from=?, "
            "trashed_to=?, updated_at=? WHERE id=?",
            (iso_now(), from_path, to_path, iso_now(), space_id))
        conn.execute("DELETE FROM api_key_grants WHERE space_id = ?", (space_id,))
    audit(data_root, actor_kind="admin_session", actor_user_id=actor_user_id,
          space_id=space_id, action="space.trash", target=space_id)
    return {"ok": True, "id": space_id}


def restore_space(data_root: str, space_id: str, *, actor_user_id: str | None = None) -> dict[str, Any]:
    with db.write_tx(data_root) as conn:
        row = conn.execute("SELECT * FROM spaces WHERE id = ?", (space_id,)).fetchone()
        if row is None:
            raise space_not_found()
        if row["status"] != "trashed":
            raise ApiError("conflict", "空间不在回收站")
        conn.execute(
            "UPDATE spaces SET status='active', trashed_at=NULL, trashed_from=NULL, "
            "trashed_to=NULL, updated_at=? WHERE id=?",
            (iso_now(), space_id))
    audit(data_root, actor_kind="admin_session", actor_user_id=actor_user_id,
          space_id=space_id, action="space.restore", target=space_id)
    return {"ok": True, "id": space_id}


def purge_space(data_root: str, space_id: str, *, actor_user_id: str | None = None) -> dict[str, Any]:
    with db.write_tx(data_root) as conn:
        row = conn.execute("SELECT * FROM spaces WHERE id = ?", (space_id,)).fetchone()
        if row is None:
            raise space_not_found()
        if row["status"] != "trashed":
            raise ApiError("conflict", "只能彻底删除回收站里的空间")
        # Agent 会话没有外键约束：随空间一起清理，避免孤儿数据。
        conn.execute(
            "DELETE FROM agent_messages WHERE session_id IN"
            " (SELECT id FROM agent_sessions WHERE space_id = ?)", (space_id,))
        conn.execute("DELETE FROM agent_sessions WHERE space_id = ?", (space_id,))
        conn.execute("DELETE FROM skill_usage WHERE space_id = ?", (space_id,))
        conn.execute("DELETE FROM spaces WHERE id = ?", (space_id,))
    audit(data_root, actor_kind="admin_session", actor_user_id=actor_user_id,
          space_id=None, action="space.purge", target=space_id)
    return {"ok": True, "id": space_id}


def count_spaces_for_user(data_root: str, user_id: str) -> int:
    with db.connection(data_root) as conn:
        return conn.execute(
            "SELECT COUNT(*) AS n FROM space_members WHERE user_id = ?", (user_id,)
        ).fetchone()["n"]
