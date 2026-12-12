"""注册表：用户 / 空间 / 成员 / 密钥 / 授权 / 审计。

所有运行数据在 ``runtime.db``；记忆正文仍在空间目录里的 Markdown。
写操作都在 ``db.write_tx`` 里完成，跨表变更原子提交。

约定：

- 每个用户建号时自动建一个「初始空间」（owner=本人），不设默认空间字段；
- 每个空间恰好一个 owner；owner/admin 的 ``memory_access`` 强制 ``all``；
- key 必须至少关联一个空间；grants / expires_at 创建后不可改，只能新建/轮换/撤销；
- 移除成员会撤销该用户名下所有 key 在该空间的 grant（唯一的事后授权变化）。
"""

from __future__ import annotations

import datetime
import hashlib
import hmac
import json
import re
import secrets
import sqlite3
from typing import Any

import db
from errors import (ApiError, forbidden, invalid_argument, not_found,
                    space_not_found)

USER_ROLES = ("admin", "user")
SPACE_ROLES = ("owner", "admin", "writer", "reader")
MEMORY_ACCESS = ("self", "all")
GRANT_PERMISSIONS = ("read", "write")
WRITER_ROLES = ("owner", "admin", "writer")
ADMIN_ROLES = ("owner", "admin")


def iso_now() -> str:
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def hash_secret(value: str) -> str:
    return hashlib.sha256(str(value).encode("utf-8")).hexdigest()


def _slug(name: str) -> str:
    token = "".join(ch for ch in str(name).lower() if ch.isalnum() or ch in "-_")[:12].strip("-_")
    return token or "user"


def new_user_id(name: str) -> str:
    return f"{_slug(name)}-{secrets.token_hex(3)}"


def new_space_id() -> str:
    return "sp_" + secrets.token_hex(8)


def new_key_id() -> str:
    return "key_" + secrets.token_hex(6)


def new_token(key_id: str) -> str:
    return f"sgm_{key_id}_{secrets.token_hex(16)}"


def force_memory_access(role: str, memory_access: str | None) -> str:
    if role in ADMIN_ROLES:
        return "all"
    value = str(memory_access or "self").strip().lower()
    if value not in MEMORY_ACCESS:
        raise ApiError("invalid_memory_access", "memoryAccess 只能是 self 或 all")
    return value


def role_can_write(role: str) -> bool:
    return role in WRITER_ROLES


def role_can_manage(role: str) -> bool:
    return role in ADMIN_ROLES


def _user_view(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "name": row["name"],
        "role": row["role"],
        "status": row["status"],
        "createdAt": row["created_at"],
        "updatedAt": row["updated_at"],
        "lastLoginAt": row["last_login_at"],
        "disabled": row["status"] != "active",
    }


def _space_view(row: sqlite3.Row) -> dict[str, Any]:
    try:
        settings = json.loads(row["settings_json"] or "{}")
    except json.JSONDecodeError:
        settings = {}
    return {
        "id": row["id"],
        "name": row["name"],
        "ownerUserId": row["owner_user_id"],
        "status": row["status"],
        "storageMode": row["storage_mode"],
        "storagePath": row["storage_path"],
        "settings": settings if isinstance(settings, dict) else {},
        "providerPolicy": _json_obj(row["provider_policy_json"]),
        "createdAt": row["created_at"],
        "updatedAt": row["updated_at"],
        "trashedAt": row["trashed_at"],
        "trashedFrom": row["trashed_from"],
        "trashedTo": row["trashed_to"],
    }


def _json_obj(raw: Any) -> dict[str, Any]:
    try:
        value = json.loads(raw or "{}")
    except (TypeError, json.JSONDecodeError):
        return {}
    return value if isinstance(value, dict) else {}


def _member_view(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "userId": row["user_id"],
        "spaceId": row["space_id"],
        "role": row["role"],
        "memoryAccess": row["memory_access"],
        "joinedAt": row["joined_at"],
        "invitedBy": row["invited_by"],
    }


# ---------------------------------------------------------------------------
# 用户
# ---------------------------------------------------------------------------


def _get_user_row(conn: sqlite3.Connection, user_id: str) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()


def _get_user_by_name(conn: sqlite3.Connection, name: str) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM users WHERE name = ?", (name,)).fetchone()


def get_user(data_root: str, user_id: str) -> dict[str, Any] | None:
    with db.connection(data_root) as conn:
        row = _get_user_row(conn, user_id)
        return _user_view(row) if row else None


def get_user_by_name(data_root: str, name: str) -> dict[str, Any] | None:
    with db.connection(data_root) as conn:
        row = _get_user_by_name(conn, str(name or "").strip())
        return _user_view(row) if row else None


def list_users(data_root: str) -> list[dict[str, Any]]:
    with db.connection(data_root) as conn:
        rows = conn.execute("SELECT * FROM users ORDER BY created_at").fetchall()
        result = []
        for row in rows:
            view = _user_view(row)
            view["spaceCount"] = conn.execute(
                "SELECT COUNT(*) AS n FROM space_members WHERE user_id = ?", (row["id"],)
            ).fetchone()["n"]
            view["keyCount"] = conn.execute(
                "SELECT COUNT(*) AS n FROM api_keys WHERE owner_user_id = ? AND status = 'active'",
                (row["id"],),
            ).fetchone()["n"]
            result.append(view)
        return result


def create_user(data_root: str, name: str, role: str = "user", password: str | None = None,
                *, with_space: bool = True, space_name: str | None = None,
                settings: dict[str, Any] | None = None) -> dict[str, Any]:
    """建账号 + 初始空间 + owner 成员，一条事务。返回一次明文密码与初始空间。"""
    name = str(name or "").strip()
    if not name:
        raise invalid_argument("name 不能为空")
    if role not in USER_ROLES:
        raise invalid_argument(f"role 只能是 {'/'.join(USER_ROLES)}")
    password = str(password or secrets.token_urlsafe(12))
    if len(password) < 6:
        raise invalid_argument("密码至少 6 位")

    with db.write_tx(data_root) as conn:
        if _get_user_by_name(conn, name) is not None:
            raise ApiError("conflict", f"用户名已存在：{name}")
        user_id = new_user_id(name)
        while _get_user_row(conn, user_id) is not None:
            user_id = new_user_id(name)
        now = iso_now()
        conn.execute(
            "INSERT INTO users(id, name, role, password_hash, status, created_at, updated_at) "
            "VALUES(?,?,?,?, 'active', ?, ?)",
            (user_id, name, role, hash_secret(password), now, now),
        )
        space = None
        if with_space:
            space = _create_space_tx(conn, owner_id=user_id,
                                     name=str(space_name or f"{name} 的空间").strip() or f"{name} 的空间",
                                     settings=settings, is_initial=True)
        user = _user_view(_get_user_row(conn, user_id))
    return {"ok": True, "user": user, "password": password, "space": space}


def change_password(data_root: str, user_id: str, password: str, *,
                    actor_user_id: str | None = None) -> dict[str, Any]:
    password = str(password or "")
    if len(password) < 6:
        raise invalid_argument("密码至少 6 位")
    with db.write_tx(data_root) as conn:
        if _get_user_row(conn, user_id) is None:
            raise not_found(f"用户不存在：{user_id}")
        conn.execute("UPDATE users SET password_hash = ?, updated_at = ? WHERE id = ?",
                     (hash_secret(password), iso_now(), user_id))
    audit(data_root, actor_kind="admin_session", actor_user_id=actor_user_id or user_id,
          action="user.password", target=user_id)
    return {"ok": True, "id": user_id}


def set_user_status(data_root: str, user_id: str, status: str, *,
                    actor_user_id: str | None = None) -> dict[str, Any]:
    if status not in ("active", "disabled"):
        raise invalid_argument("status 只能是 active/disabled")
    with db.write_tx(data_root) as conn:
        row = _get_user_row(conn, user_id)
        if row is None:
            raise not_found(f"用户不存在：{user_id}")
        if status == "disabled" and row["role"] == "admin":
            active_admins = conn.execute(
                "SELECT COUNT(*) AS n FROM users WHERE role='admin' AND status='active' AND id <> ?",
                (user_id,)).fetchone()["n"]
            if active_admins == 0:
                raise ApiError("conflict", "不能禁用最后一个系统管理员")
        conn.execute("UPDATE users SET status = ?, updated_at = ? WHERE id = ?",
                     (status, iso_now(), user_id))
    audit(data_root, actor_kind="admin_session", actor_user_id=actor_user_id or user_id,
          action="user.status", target=user_id, detail={"status": status})
    return {"ok": True, "id": user_id, "status": status}


def set_user_role(data_root: str, user_id: str, role: str, *,
                  actor_user_id: str | None = None) -> dict[str, Any]:
    if role not in USER_ROLES:
        raise invalid_argument(f"role 只能是 {'/'.join(USER_ROLES)}")
    with db.write_tx(data_root) as conn:
        row = _get_user_row(conn, user_id)
        if row is None:
            raise not_found(f"用户不存在：{user_id}")
        if row["role"] == "admin" and role != "admin":
            active_admins = conn.execute(
                "SELECT COUNT(*) AS n FROM users WHERE role='admin' AND status='active' AND id <> ?",
                (user_id,)).fetchone()["n"]
            if active_admins == 0:
                raise ApiError("conflict", "不能降级最后一个系统管理员")
        conn.execute("UPDATE users SET role = ?, updated_at = ? WHERE id = ?",
                     (role, iso_now(), user_id))
    audit(data_root, actor_kind="admin_session", actor_user_id=actor_user_id or user_id,
          action="user.role", target=user_id, detail={"role": role})
    return {"ok": True, "id": user_id, "role": role}


def delete_user(data_root: str, user_id: str, *,
                actor_user_id: str | None = None) -> dict[str, Any]:
    """删除用户；仍是某空间 owner 时拒绝（先转移或删空间）。"""
    with db.write_tx(data_root) as conn:
        row = _get_user_row(conn, user_id)
        if row is None:
            raise not_found(f"用户不存在：{user_id}")
        owned = conn.execute(
            "SELECT id, name FROM spaces WHERE owner_user_id = ? AND status <> 'trashed'",
            (user_id,)).fetchall()
        if owned:
            names = "、".join(item["name"] for item in owned)
            raise ApiError("conflict", f"该用户仍是空间 owner：{names}；请先转移所有权或删除空间")
        if row["role"] == "admin":
            active_admins = conn.execute(
                "SELECT COUNT(*) AS n FROM users WHERE role='admin' AND status='active' AND id <> ?",
                (user_id,)).fetchone()["n"]
            if active_admins == 0:
                raise ApiError("conflict", "不能删除最后一个系统管理员")
        # 回收站里的空间没有恢复入口依赖时，随用户一起删除，避免外键失败。
        conn.execute("DELETE FROM spaces WHERE owner_user_id = ? AND status = 'trashed'",
                     (user_id,))
        conn.execute("DELETE FROM users WHERE id = ?", (user_id,))
    audit(data_root, actor_kind="admin_session", actor_user_id=actor_user_id or user_id,
          action="user.delete", target=user_id)
    return {"ok": True, "id": user_id}


def verify_password(data_root: str, name: str, password: str) -> dict[str, Any] | None:
    """任意 active 用户用账号密码登录。"""
    name = str(name or "").strip()
    digest = hash_secret(str(password or ""))
    if not name or not password:
        return None
    try:
        with db.connection(data_root) as conn:
            row = _get_user_by_name(conn, name)
    except sqlite3.DatabaseError:
        return None
    if row is None or row["status"] != "active":
        return None
    if not hmac.compare_digest(digest, str(row["password_hash"] or "")):
        return None
    return _user_view(row)


def touch_login(data_root: str, user_id: str) -> None:
    try:
        with db.write_tx(data_root) as conn:
            conn.execute("UPDATE users SET last_login_at = ? WHERE id = ?", (iso_now(), user_id))
    except sqlite3.DatabaseError:
        pass


# ---------------------------------------------------------------------------
# 空间
# ---------------------------------------------------------------------------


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
               "u.name AS owner_name FROM spaces s "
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
        conn.execute("DELETE FROM spaces WHERE id = ?", (space_id,))
    audit(data_root, actor_kind="admin_session", actor_user_id=actor_user_id,
          space_id=None, action="space.purge", target=space_id)
    return {"ok": True, "id": space_id}


# ---------------------------------------------------------------------------
# 成员
# ---------------------------------------------------------------------------


def member_of(data_root: str, space_id: str, user_id: str) -> dict[str, Any] | None:
    with db.connection(data_root) as conn:
        row = conn.execute(
            "SELECT * FROM space_members WHERE space_id = ? AND user_id = ?",
            (space_id, user_id)).fetchone()
        return _member_view(row) if row else None


def list_members(data_root: str, space_id: str) -> list[dict[str, Any]]:
    with db.connection(data_root) as conn:
        rows = conn.execute(
            "SELECT m.*, u.name, u.role AS user_role, u.status AS user_status "
            "FROM space_members m JOIN users u ON u.id = m.user_id "
            "WHERE m.space_id = ? ORDER BY CASE m.role "
            "WHEN 'owner' THEN 0 WHEN 'admin' THEN 1 WHEN 'writer' THEN 2 ELSE 3 END, u.name",
            (space_id,)).fetchall()
        result = []
        for row in rows:
            view = _member_view(row)
            view["name"] = row["name"]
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


def count_spaces_for_user(data_root: str, user_id: str) -> int:
    with db.connection(data_root) as conn:
        return conn.execute(
            "SELECT COUNT(*) AS n FROM space_members WHERE user_id = ?", (user_id,)
        ).fetchone()["n"]


# ---------------------------------------------------------------------------
# 密钥
# ---------------------------------------------------------------------------


def _key_grants(conn: sqlite3.Connection, key_id: str) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT g.space_id, g.permission, s.name AS space_name, s.status AS space_status "
        "FROM api_key_grants g LEFT JOIN spaces s ON s.id = g.space_id "
        "WHERE g.key_id = ? ORDER BY g.created_at", (key_id,)).fetchall()
    return [{"spaceId": row["space_id"], "spaceName": row["space_name"],
             "permission": row["permission"], "spaceStatus": row["space_status"]}
            for row in rows]


def _key_view(conn: sqlite3.Connection, row: sqlite3.Row, *,
              include_owner: bool = False) -> dict[str, Any]:
    view = {
        "id": row["id"],
        "name": row["name"],
        "ownerUserId": row["owner_user_id"],
        "hint": row["key_hint"],
        "status": row["status"],
        "createdAt": row["created_at"],
        "lastUsedAt": row["last_used_at"],
        "expiresAt": row["expires_at"],
        "revokedAt": row["revoked_at"],
        "grants": _key_grants(conn, row["id"]),
    }
    if include_owner:
        owner = _get_user_row(conn, row["owner_user_id"])
        view["ownerName"] = owner["name"] if owner else None
    return view


def create_key(data_root: str, owner_id: str, name: str, grants: list[dict[str, Any]],
               expires_at: str | None = None, *,
               actor_user_id: str | None = None) -> dict[str, Any]:
    """建 key：必须至少 1 个 grant；权限不得超过 owner 在该空间的角色能力。"""
    name = str(name or "").strip() or "未命名密钥"
    if not isinstance(grants, list) or not grants:
        raise ApiError("grants_required", "新建 key 必须至少关联一个空间")
    seen: dict[str, str] = {}
    for grant in grants:
        if not isinstance(grant, dict):
            raise invalid_argument("grants 每项必须是 {spaceId, permission}")
        space_id = str(grant.get("spaceId") or "").strip()
        permission = str(grant.get("permission") or "").strip().lower()
        if not space_id:
            raise invalid_argument("grant 缺少 spaceId")
        if permission not in GRANT_PERMISSIONS:
            raise invalid_argument("permission 只能是 read/write")
        if space_id in seen:
            raise invalid_argument(f"重复的空间授权：{space_id}")
        seen[space_id] = permission
    if expires_at:
        try:
            expires = datetime.datetime.fromisoformat(str(expires_at))
        except ValueError:
            raise invalid_argument("expiresAt 必须是 ISO 8601 时间")
        if expires.tzinfo is None:
            expires = expires.astimezone()
        if expires.timestamp() <= datetime.datetime.now().astimezone().timestamp():
            raise invalid_argument("expiresAt 必须晚于当前时间")
        expires_at = expires.isoformat(timespec="seconds")

    with db.write_tx(data_root) as conn:
        if _get_user_row(conn, owner_id) is None:
            raise not_found(f"用户不存在：{owner_id}")
        for space_id, permission in seen.items():
            space = conn.execute("SELECT * FROM spaces WHERE id = ?", (space_id,)).fetchone()
            if space is None or space["status"] == "trashed":
                raise space_not_found(f"空间不存在：{space_id}")
            member = conn.execute("SELECT * FROM space_members WHERE space_id=? AND user_id=?",
                                  (space_id, owner_id)).fetchone()
            if member is None:
                raise forbidden(f"你不在空间 {space['name']} 里，不能给 key 授权")
            if permission == "write" and not role_can_write(member["role"]):
                raise forbidden(f"你在空间 {space['name']} 是 {member['role']}，不能创建 write key")
            if space["status"] == "migrating" and permission == "write":
                raise ApiError("space_not_writable", "空间正在迁移存储，暂不能新建 write key")
        key_id = new_key_id()
        while conn.execute("SELECT 1 FROM api_keys WHERE id = ?", (key_id,)).fetchone():
            key_id = new_key_id()
        token = new_token(key_id)
        now = iso_now()
        conn.execute(
            "INSERT INTO api_keys(id, name, owner_user_id, key_hash, key_hint, status, "
            "created_at, expires_at) VALUES(?,?,?,?,?, 'active', ?, ?)",
            (key_id, name, owner_id, hash_secret(token), token[:24], now, expires_at))
        for space_id, permission in seen.items():
            conn.execute(
                "INSERT INTO api_key_grants(key_id, space_id, permission, created_at) "
                "VALUES(?,?,?,?)", (key_id, space_id, permission, now))
        row = conn.execute("SELECT * FROM api_keys WHERE id = ?", (key_id,)).fetchone()
        view = _key_view(conn, row)
    audit(data_root, actor_kind="admin_session", actor_user_id=actor_user_id or owner_id,
          action="key.create", target=key_id,
          detail={"spaceIds": list(seen)})
    return {"ok": True, "token": token, "key": view}


def list_keys(data_root: str, *, owner_id: str | None = None, space_id: str | None = None,
              status: str | None = None) -> list[dict[str, Any]]:
    with db.connection(data_root) as conn:
        sql = "SELECT DISTINCT k.* FROM api_keys k "
        params: list[Any] = []
        if space_id:
            sql += "JOIN api_key_grants g ON g.key_id = k.id AND g.space_id = ? "
            params.append(space_id)
        where = []
        if owner_id:
            where.append("k.owner_user_id = ?")
            params.append(owner_id)
        if status:
            where.append("k.status = ?")
            params.append(status)
        if where:
            sql += "WHERE " + " AND ".join(where) + " "
        sql += "ORDER BY k.created_at DESC"
        rows = conn.execute(sql, params).fetchall()
        return [_key_view(conn, row, include_owner=True) for row in rows]


def rename_key(data_root: str, key_id: str, name: str, *,
               actor_user_id: str | None = None) -> dict[str, Any]:
    name = str(name or "").strip()
    if not name:
        raise invalid_argument("name 不能为空")
    with db.write_tx(data_root) as conn:
        row = conn.execute("SELECT * FROM api_keys WHERE id = ?", (key_id,)).fetchone()
        if row is None:
            raise not_found("key 不存在")
        conn.execute("UPDATE api_keys SET name = ? WHERE id = ?", (name, key_id))
        row = conn.execute("SELECT * FROM api_keys WHERE id = ?", (key_id,)).fetchone()
        view = _key_view(conn, row, include_owner=True)
    audit(data_root, actor_kind="admin_session", actor_user_id=actor_user_id,
          action="key.rename", target=key_id)
    return {"ok": True, "key": view}


def rotate_key(data_root: str, key_id: str, *,
               actor_user_id: str | None = None) -> dict[str, Any]:
    """只换 secret；grants / expires_at 保持不变。"""
    with db.write_tx(data_root) as conn:
        row = conn.execute("SELECT * FROM api_keys WHERE id = ?", (key_id,)).fetchone()
        if row is None:
            raise not_found("key 不存在")
        if row["status"] != "active":
            raise ApiError("conflict", "已撤销的 key 不能轮换")
        token = new_token(key_id)
        conn.execute("UPDATE api_keys SET key_hash = ?, key_hint = ? WHERE id = ?",
                     (hash_secret(token), token[:24], key_id))
        row = conn.execute("SELECT * FROM api_keys WHERE id = ?", (key_id,)).fetchone()
        view = _key_view(conn, row, include_owner=True)
    audit(data_root, actor_kind="admin_session", actor_user_id=actor_user_id,
          action="key.rotate", target=key_id)
    return {"ok": True, "token": token, "key": view}


def revoke_key(data_root: str, key_id: str, *,
               actor_user_id: str | None = None) -> dict[str, Any]:
    with db.write_tx(data_root) as conn:
        row = conn.execute("SELECT * FROM api_keys WHERE id = ?", (key_id,)).fetchone()
        if row is None:
            raise not_found("key 不存在")
        if row["status"] == "revoked":
            return {"ok": True, "id": key_id, "status": "revoked"}
        conn.execute("UPDATE api_keys SET status='revoked', revoked_at=? WHERE id=?",
                     (iso_now(), key_id))
    audit(data_root, actor_kind="admin_session", actor_user_id=actor_user_id,
          action="key.revoke", target=key_id)
    return {"ok": True, "id": key_id, "status": "revoked"}


def verify_key(data_root: str, token: str) -> dict[str, Any] | None:
    """token → {key, user, grants}；过期/撤销/owner 禁用都返回 None。"""
    token = str(token or "").strip()
    if not token:
        return None
    digest = hash_secret(token)
    try:
        with db.connection(data_root) as conn:
            row = conn.execute("SELECT * FROM api_keys WHERE key_hash = ?", (digest,)).fetchone()
            if row is None or row["status"] != "active":
                return None
            owner = _get_user_row(conn, row["owner_user_id"])
            if owner is None or owner["status"] != "active":
                return None
            expires_at = row["expires_at"]
            if expires_at:
                try:
                    if datetime.datetime.fromisoformat(expires_at).timestamp() < datetime.datetime.now().timestamp():
                        return None
                except ValueError:
                    return None
            grants = {grant["spaceId"]: grant["permission"]
                      for grant in _key_grants(conn, row["id"])}
            if not grants:
                # grants 被成员级联撤销后 key 不再可用（不能变成“任意空间”凭证）。
                return None
            return {"key": _key_view(conn, row), "user": _user_view(owner),
                    "grants": grants}
    except sqlite3.DatabaseError:
        return None


def touch_key(data_root: str, key_id: str) -> None:
    """last_used_at 限频更新（5 分钟）。"""
    try:
        with db.write_tx(data_root) as conn:
            row = conn.execute("SELECT last_used_at FROM api_keys WHERE id = ?", (key_id,)).fetchone()
            if row is None:
                return
            last = row["last_used_at"]
            now = datetime.datetime.now().astimezone()
            if last:
                try:
                    if (now - datetime.datetime.fromisoformat(last)).total_seconds() < 300:
                        return
                except ValueError:
                    pass
            conn.execute("UPDATE api_keys SET last_used_at = ? WHERE id = ?",
                         (now.isoformat(timespec="seconds"), key_id))
    except sqlite3.DatabaseError:
        pass


# ---------------------------------------------------------------------------
# 审计
# ---------------------------------------------------------------------------


def audit(data_root: str, *, actor_kind: str, action: str,
          actor_user_id: str | None = None, api_key_id: str | None = None,
          space_id: str | None = None, target: str | None = None,
          detail: dict[str, Any] | None = None,
          request_id: str | None = None) -> None:
    try:
        with db.write_tx(data_root) as conn:
            conn.execute(
                "INSERT INTO audit_events(ts, actor_kind, actor_user_id, api_key_id, space_id, "
                "action, target, detail_json, request_id) VALUES(?,?,?,?,?,?,?,?,?)",
                (iso_now(), actor_kind, actor_user_id, api_key_id, space_id, action, target,
                 json.dumps(detail, ensure_ascii=False) if detail else None, request_id))
    except sqlite3.DatabaseError:
        # 审计失败不阻断主流程。
        pass


def list_audit(data_root: str, *, limit: int = 100, space_id: str | None = None) -> list[dict[str, Any]]:
    limit = min(500, max(1, int(limit or 100)))
    with db.connection(data_root) as conn:
        if space_id:
            rows = conn.execute("SELECT * FROM audit_events WHERE space_id = ? ORDER BY id DESC LIMIT ?",
                                (space_id, limit)).fetchall()
        else:
            rows = conn.execute("SELECT * FROM audit_events ORDER BY id DESC LIMIT ?",
                                (limit,)).fetchall()
        result = []
        for row in rows:
            detail = None
            if row["detail_json"]:
                try:
                    detail = json.loads(row["detail_json"])
                except json.JSONDecodeError:
                    detail = None
            result.append({
                "id": row["id"], "ts": row["ts"], "actorKind": row["actor_kind"],
                "actorUserId": row["actor_user_id"], "apiKeyId": row["api_key_id"],
                "spaceId": row["space_id"], "action": row["action"],
                "target": row["target"], "detail": detail, "requestId": row["request_id"],
            })
        return result


def stats(data_root: str) -> dict[str, Any]:
    with db.connection(data_root) as conn:
        counts = {
            "users": conn.execute("SELECT COUNT(*) AS n FROM users").fetchone()["n"],
            "spaces": conn.execute("SELECT COUNT(*) AS n FROM spaces WHERE status <> 'trashed'").fetchone()["n"],
            "trashedSpaces": conn.execute("SELECT COUNT(*) AS n FROM spaces WHERE status = 'trashed'").fetchone()["n"],
            "keys": conn.execute("SELECT COUNT(*) AS n FROM api_keys WHERE status = 'active'").fetchone()["n"],
            "members": conn.execute("SELECT COUNT(*) AS n FROM space_members").fetchone()["n"],
        }
    return counts
