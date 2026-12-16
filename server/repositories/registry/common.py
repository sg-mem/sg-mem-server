"""ID/令牌生成、密码散列、角色能力判断与时间工具。"""

from __future__ import annotations

import datetime
import hashlib
import hmac
import secrets

from server.core.errors import ApiError

from .types import ADMIN_ROLES, MEMORY_ACCESS, WRITER_ROLES

PASSWORD_SCHEME = "pbkdf2_sha256"
PASSWORD_ITERATIONS = 600_000


def iso_now() -> str:
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def hash_secret(value: str) -> str:
    """高熵随机 token（API key / 旧 token）的快速哈希；不用于用户密码。"""
    return hashlib.sha256(str(value).encode("utf-8")).hexdigest()


def hash_password(password: str) -> str:
    """用户密码：PBKDF2-HMAC-SHA256 + 每用户随机 salt，禁止再存裸 SHA-256。"""
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", str(password).encode("utf-8"), salt,
                                 PASSWORD_ITERATIONS)
    return f"{PASSWORD_SCHEME}${PASSWORD_ITERATIONS}${salt.hex()}${digest.hex()}"


def verify_password_hash(stored: str, password: str) -> tuple[bool, bool]:
    """校验密码哈希，返回 ``(是否匹配, 是否需要升级为 PBKDF2)``。

    兼容旧版裸 SHA-256（64 位十六进制）；登录成功后调用方负责把旧哈希升级。
    """
    text = str(stored or "")
    if text.startswith(f"{PASSWORD_SCHEME}$"):
        parts = text.split("$")
        if len(parts) != 4:
            return False, False
        try:
            iterations = int(parts[1])
            salt = bytes.fromhex(parts[2])
            expected = bytes.fromhex(parts[3])
        except (TypeError, ValueError):
            return False, False
        if iterations < 1 or iterations > 5_000_000:
            return False, False
        candidate = hashlib.pbkdf2_hmac("sha256", str(password).encode("utf-8"), salt,
                                        iterations)
        return hmac.compare_digest(candidate, expected), False
    if len(text) == 64:
        try:
            bytes.fromhex(text)
        except ValueError:
            return False, False
        candidate = hashlib.sha256(str(password).encode("utf-8")).hexdigest()
        return hmac.compare_digest(candidate, text), True
    return False, False


def clean_username(raw: object) -> str:
    """用户名即用户 ID，也是所有空间 ``user/<username>/`` 的目录名。

    因此除唯一性外还必须保证是安全的单段路径：不含空白、斜杠和控制字符。
    """
    name = str(raw or "").strip()
    if not name:
        raise ApiError("invalid_argument", "用户名不能为空")
    if len(name) > 64:
        raise ApiError("invalid_argument", "用户名不能超过 64 个字符")
    if name in (".", ".."):
        raise ApiError("invalid_argument", "用户名不合法")
    if any(char.isspace() or char in "/\\" or ord(char) < 32 or ord(char) == 127
           for char in name):
        raise ApiError("invalid_argument", "用户名不能包含空白、斜杠或控制字符")
    return name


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
