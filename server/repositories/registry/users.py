"""用户生命周期：创建、改密、停用、删除、登录校验。"""

from __future__ import annotations

import secrets
import sqlite3
from typing import Any

from server.core.errors import ApiError, invalid_argument, not_found
from server.repositories import db

from .audit import audit
from .common import clean_username, hash_password, iso_now, verify_password_hash
from .rows import _get_user_by_name, _get_user_by_name_ci, _get_user_row, _user_view
from .spaces import _create_space_tx
from .types import USER_ROLES

_DUMMY_PASSWORD_HASH: str | None = None


def _dummy_password_hash() -> str:
    """用户名不存在时也跑一次等价校验，降低按响应时间枚举用户名的风险。"""
    global _DUMMY_PASSWORD_HASH
    if _DUMMY_PASSWORD_HASH is None:
        _DUMMY_PASSWORD_HASH = hash_password(secrets.token_urlsafe(16))
    return _DUMMY_PASSWORD_HASH


def _clean_nickname(raw: Any, fallback: str) -> str:
    """昵称可改、可为空（空则回退用户名）；不允许换行等控制字符。"""
    value = str(raw or "").strip()
    if not value:
        return fallback
    if len(value) > 64:
        raise invalid_argument("昵称不能超过 64 个字符")
    if any(char in value for char in "\r\n\t"):
        raise invalid_argument("昵称不能包含换行或制表符")
    return value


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
                settings: dict[str, Any] | None = None,
                nickname: str | None = None) -> dict[str, Any]:
    """建账号 + 初始空间 + owner 成员，一条事务。返回一次明文密码与初始空间。

    用户名是全局唯一身份（同时就是用户 ID 与 ``user/<username>/`` 目录名），创建后不可修改；
    昵称只是可修改的显示名。
    """
    name = clean_username(name)
    if role not in USER_ROLES:
        raise invalid_argument(f"role 只能是 {'/'.join(USER_ROLES)}")
    password = str(password or secrets.token_urlsafe(12))
    if len(password) < 6:
        raise invalid_argument("密码至少 6 位")
    nickname_value = _clean_nickname(nickname, fallback=name)

    with db.write_tx(data_root) as conn:
        if _get_user_by_name_ci(conn, name) is not None:
            raise ApiError("conflict", f"用户名已存在：{name}")
        user_id = name
        now = iso_now()
        conn.execute(
            "INSERT INTO users(id, name, nickname, role, password_hash, status, created_at, updated_at) "
            "VALUES(?,?,?,?,?, 'active', ?, ?)",
            (user_id, name, nickname_value, role, hash_password(password), now, now),
        )
        space = None
        if with_space:
            space = _create_space_tx(conn, owner_id=user_id,
                                     name=str(space_name or f"{name} 的空间").strip() or f"{name} 的空间",
                                     settings=settings, is_initial=True)
        user = _user_view(_get_user_row(conn, user_id))
    return {"ok": True, "user": user, "password": password, "space": space}


def set_user_locale(data_root: str, user_id: str, locale: str) -> None:
    """保存管理台界面语言偏好（空串表示跟随浏览器）。"""
    with db.write_tx(data_root) as conn:
        row = _get_user_row(conn, user_id)
        if row is None:
            raise not_found(f"用户不存在：{user_id}")
        conn.execute("UPDATE users SET locale = ?, updated_at = ? WHERE id = ?",
                     (locale, iso_now(), user_id))


def set_user_nickname(data_root: str, user_id: str, nickname: str,
                      *, actor_user_id: str | None = None) -> dict[str, Any]:
    """修改昵称；空串回退为用户名。用户名（name）不在此处、也不允许任何接口修改。"""
    with db.write_tx(data_root) as conn:
        row = _get_user_row(conn, user_id)
        if row is None:
            raise not_found(f"用户不存在：{user_id}")
        value = _clean_nickname(nickname, fallback=str(row["name"]))
        conn.execute("UPDATE users SET nickname = ?, updated_at = ? WHERE id = ?",
                     (value, iso_now(), user_id))
    audit(data_root, actor_kind="admin_session", actor_user_id=actor_user_id or user_id,
          action="user.nickname", target=user_id, detail={"nickname": value})
    return {"ok": True, "id": user_id, "nickname": value, "user": get_user(data_root, user_id)}


def change_password(data_root: str, user_id: str, password: str, *,
                    actor_user_id: str | None = None) -> dict[str, Any]:
    password = str(password or "")
    if len(password) < 6:
        raise invalid_argument("密码至少 6 位")
    with db.write_tx(data_root) as conn:
        if _get_user_row(conn, user_id) is None:
            raise not_found(f"用户不存在：{user_id}")
        conn.execute("UPDATE users SET password_hash = ?, updated_at = ? WHERE id = ?",
                     (hash_password(password), iso_now(), user_id))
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
        # Agent 会话没有外键约束：按用户清理（含其在别人空间里的会话）。
        conn.execute(
            "DELETE FROM agent_messages WHERE session_id IN"
            " (SELECT id FROM agent_sessions WHERE user_id = ?)", (user_id,))
        conn.execute("DELETE FROM agent_sessions WHERE user_id = ?", (user_id,))
        conn.execute("DELETE FROM users WHERE id = ?", (user_id,))
    audit(data_root, actor_kind="admin_session", actor_user_id=actor_user_id or user_id,
          action="user.delete", target=user_id)
    return {"ok": True, "id": user_id}


def verify_password(data_root: str, name: str, password: str) -> dict[str, Any] | None:
    """任意 active 用户用账号密码登录；旧版裸 SHA-256 在成功登录后自动升级。"""
    name = str(name or "").strip()
    if not name or not password:
        return None
    try:
        with db.connection(data_root) as conn:
            row = _get_user_by_name(conn, name)
    except sqlite3.DatabaseError:
        return None
    if row is None or row["status"] != "active":
        # 不存在/禁用的用户也做一次等价耗时的校验，避免时间差枚举账号。
        try:
            verify_password_hash(_dummy_password_hash(), str(password))
        except Exception:  # noqa: BLE001 - 脱敏兜底
            pass
        return None
    ok, needs_upgrade = verify_password_hash(str(row["password_hash"] or ""), str(password))
    if not ok:
        return None
    if needs_upgrade:
        try:
            with db.write_tx(data_root) as conn:
                conn.execute(
                    "UPDATE users SET password_hash = ? WHERE id = ? AND password_hash = ?",
                    (hash_password(str(password)), row["id"], row["password_hash"]))
        except sqlite3.DatabaseError:
            pass
    return _user_view(row)


def touch_login(data_root: str, user_id: str) -> None:
    try:
        with db.write_tx(data_root) as conn:
            conn.execute("UPDATE users SET last_login_at = ? WHERE id = ?", (iso_now(), user_id))
    except sqlite3.DatabaseError:
        pass
