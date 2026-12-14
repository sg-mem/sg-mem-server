"""ID/令牌生成、密码散列、角色能力判断与时间工具。"""

from __future__ import annotations

import datetime
import hashlib
import secrets

from server.core.errors import ApiError

from .types import ADMIN_ROLES, MEMORY_ACCESS, WRITER_ROLES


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
