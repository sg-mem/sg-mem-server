"""API key：创建、轮换、撤销与校验。"""

from __future__ import annotations

import datetime
import sqlite3
from typing import Any

from server.core.errors import ApiError, forbidden, invalid_argument, not_found, space_not_found
from server.repositories import db

from .audit import audit
from .common import hash_secret, iso_now, new_key_id, new_token, role_can_write
from .rows import _get_user_row, _user_view
from .types import GRANT_PERMISSIONS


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
        "canReveal": bool(row["key_secret"]),
    }
    if include_owner:
        owner = _get_user_row(conn, row["owner_user_id"])
        view["ownerName"] = owner["name"] if owner else None
    return view


def _normalize_grants(grants: list[dict[str, Any]]) -> dict[str, str]:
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
    return seen


def _validate_grants(conn: sqlite3.Connection, owner_id: str, seen: dict[str, str]) -> None:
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


def create_key(data_root: str, owner_id: str, name: str, grants: list[dict[str, Any]],
               expires_at: str | None = None, *,
               actor_user_id: str | None = None) -> dict[str, Any]:
    """建 key：必须至少 1 个 grant；权限不得超过 owner 在该空间的角色能力。"""
    name = str(name or "").strip() or "未命名密钥"
    seen = _normalize_grants(grants)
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
        _validate_grants(conn, owner_id, seen)
        key_id = new_key_id()
        while conn.execute("SELECT 1 FROM api_keys WHERE id = ?", (key_id,)).fetchone():
            key_id = new_key_id()
        token = new_token(key_id)
        now = iso_now()
        conn.execute(
            "INSERT INTO api_keys(id, name, owner_user_id, key_hash, key_hint, key_secret, "
            "status, created_at, expires_at) VALUES(?,?,?,?,?,?, 'active', ?, ?)",
            (key_id, name, owner_id, hash_secret(token), token[:24], token, now, expires_at))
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
        conn.execute("UPDATE api_keys SET key_hash = ?, key_hint = ?, key_secret = ? WHERE id = ?",
                     (hash_secret(token), token[:24], token, key_id))
        row = conn.execute("SELECT * FROM api_keys WHERE id = ?", (key_id,)).fetchone()
        view = _key_view(conn, row, include_owner=True)
    audit(data_root, actor_kind="admin_session", actor_user_id=actor_user_id,
          action="key.rotate", target=key_id)
    return {"ok": True, "token": token, "key": view}


def update_key_grants(data_root: str, key_id: str, grants: list[dict[str, Any]], *,
                      actor_user_id: str | None = None) -> dict[str, Any]:
    """更新 key 的空间授权；不改变 secret / 过期时间。"""
    seen = _normalize_grants(grants)
    with db.write_tx(data_root) as conn:
        row = conn.execute("SELECT * FROM api_keys WHERE id = ?", (key_id,)).fetchone()
        if row is None:
            raise not_found("key 不存在")
        if row["status"] != "active":
            raise ApiError("conflict", "已撤销的 key 不能修改授权")
        _validate_grants(conn, row["owner_user_id"], seen)
        conn.execute("DELETE FROM api_key_grants WHERE key_id = ?", (key_id,))
        now = iso_now()
        for space_id, permission in seen.items():
            conn.execute(
                "INSERT INTO api_key_grants(key_id, space_id, permission, created_at) "
                "VALUES(?,?,?,?)", (key_id, space_id, permission, now))
        row = conn.execute("SELECT * FROM api_keys WHERE id = ?", (key_id,)).fetchone()
        view = _key_view(conn, row, include_owner=True)
    audit(data_root, actor_kind="admin_session", actor_user_id=actor_user_id,
          action="key.grants.update", target=key_id,
          detail={"spaceIds": list(seen)})
    return {"ok": True, "key": view}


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


def reveal_key(data_root: str, key_id: str, *,
               actor_user_id: str | None = None) -> dict[str, Any]:
    """返回已保存的明文 secret，供后台随时查看/复制。"""
    with db.connection(data_root) as conn:
        row = conn.execute("SELECT * FROM api_keys WHERE id = ?", (key_id,)).fetchone()
        if row is None:
            raise not_found("key 不存在")
        if row["status"] != "active":
            raise ApiError("conflict", "已撤销的 key 不能查看")
        if not row["key_secret"]:
            raise ApiError("key_secret_unavailable",
                           "这把 key 创建于旧版本，没有保存明文；轮换后可查看和复制")
        token = row["key_secret"]
    audit(data_root, actor_kind="admin_session", actor_user_id=actor_user_id,
          action="key.reveal", target=key_id)
    return {"ok": True, "token": token}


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
