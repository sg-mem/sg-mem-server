"""数据库行 → 对外字典的映射与基础查询。"""

from __future__ import annotations

import json
import sqlite3
from typing import Any


def _user_view(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "name": row["name"],
        "nickname": (row["nickname"] or row["name"]) if "nickname" in row.keys() else row["name"],
        "role": row["role"],
        "status": row["status"],
        "createdAt": row["created_at"],
        "updatedAt": row["updated_at"],
        "lastLoginAt": row["last_login_at"],
        "locale": row["locale"] if "locale" in row.keys() else "",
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


def _member_view(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "userId": row["user_id"],
        "spaceId": row["space_id"],
        "role": row["role"],
        "memoryAccess": row["memory_access"],
        "joinedAt": row["joined_at"],
        "invitedBy": row["invited_by"],
    }


def _get_user_row(conn: sqlite3.Connection, user_id: str) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()


def _get_user_by_name(conn: sqlite3.Connection, name: str) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM users WHERE name = ?", (name,)).fetchone()


def _get_user_by_name_ci(conn: sqlite3.Connection, name: str) -> sqlite3.Row | None:
    """用户名全局唯一：查重时忽略大小写，避免 Admin / admin 并存。"""
    return conn.execute(
        "SELECT * FROM users WHERE lower(name) = lower(?)", (name,)).fetchone()


def _json_obj(raw: Any) -> dict[str, Any]:
    try:
        value = json.loads(raw or "{}")
    except (TypeError, json.JSONDecodeError):
        return {}
    return value if isinstance(value, dict) else {}
