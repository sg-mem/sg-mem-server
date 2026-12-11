"""多用户注册表：账号、令牌、隔离目录。

模型（参考 OpenViking 的 account/user/API key 分层，落到单机单服务）：

- 每个用户一条记录：``id`` / ``name`` / ``role``（admin|user）/ ``tokenHash`` / ``createdAt``。
- 令牌只存 SHA-256；创建/轮换时**只返回一次明文**，之后不可找回。
- 记忆库按用户隔离：``<data>/users/<id>/`` 下各有一整套 ``MEMORY.md``/``memories``/``captures``。
- 注册表 ``<data>/users.json``，原子写；单进程内用锁串行。

单用户模式（``multiUser=false``）完全不走这里：行为与 v0.2 一致，直接用一个目录 + 可选 token。
"""

from __future__ import annotations

import datetime
import hashlib
import hmac
import json
import os
import secrets
import threading

_LOCK = threading.RLock()
REGISTRY_VERSION = 1
ROLES = ("admin", "user")


def iso_now() -> str:
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def registry_path(data_dir: str) -> str:
    return os.path.join(data_dir, "users.json")


def hash_token(token: str) -> str:
    return hashlib.sha256(str(token).encode("utf-8")).hexdigest()


def new_token(user_id: str) -> str:
    """生成一个可读前缀的用户令牌（只显示一次）。"""
    return f"sgm_{user_id}_{secrets.token_hex(24)}"


def new_user_id(name: str) -> str:
    token = "".join(ch for ch in str(name).lower() if ch.isalnum() or ch in "-_")[:12].strip("-_")
    return f"{token or 'user'}-{secrets.token_hex(3)}"


def user_data_dir(data_dir: str, user_id: str) -> str:
    return os.path.join(data_dir, "users", user_id)


def load_registry(data_dir: str) -> dict:
    """读注册表；不存在返回空表；坏 JSON 抛 ValueError（由上层报 500，不静默丢账号）。"""
    path = registry_path(data_dir)
    if not os.path.isfile(path):
        return {"version": REGISTRY_VERSION, "users": []}
    with open(path, "r", encoding="utf-8") as handle:
        value = json.load(handle)
    if not isinstance(value, dict) or not isinstance(value.get("users"), list):
        raise ValueError("users.json 结构不合法")
    return value


def save_registry(data_dir: str, registry: dict) -> None:
    """原子写注册表。"""
    os.makedirs(os.path.dirname(registry_path(data_dir)), exist_ok=True)
    payload = json.dumps(registry, ensure_ascii=False, indent=2) + "\n"
    temporary = registry_path(data_dir) + ".tmp"
    with open(temporary, "w", encoding="utf-8") as handle:
        handle.write(payload)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temporary, registry_path(data_dir))


def public_user(user: dict) -> dict:
    """去掉哈希，返回可下发的用户信息。"""
    return {key: user.get(key) for key in ("id", "name", "role", "createdAt", "disabled") if key in user}


def list_users(data_dir: str) -> list[dict]:
    return [public_user(user) for user in load_registry(data_dir)["users"]]


def _find(registry: dict, user_id: str) -> dict | None:
    for user in registry["users"]:
        if user.get("id") == user_id:
            return user
    return None


def create_user(data_dir: str, name: str, role: str = "user") -> dict:
    """建账号并返回一次明文令牌。"""
    name = str(name or "").strip()
    if name == "":
        return {"ok": False, "message": "name 不能为空。"}
    if role not in ROLES:
        return {"ok": False, "message": f"role 只能是 {ROLES}。"}
    with _LOCK:
        registry = load_registry(data_dir)
        if any(user.get("name") == name for user in registry["users"]):
            return {"ok": False, "message": f"用户名已存在：{name}"}
        user_id = new_user_id(name)
        while _find(registry, user_id) is not None:
            user_id = new_user_id(name)
        token = new_token(user_id)
        user = {
            "id": user_id,
            "name": name,
            "role": role,
            "tokenHash": hash_token(token),
            "createdAt": iso_now(),
            "disabled": False,
        }
        registry["users"].append(user)
        registry["version"] = REGISTRY_VERSION
        save_registry(data_dir, registry)
        directory = user_data_dir(data_dir, user_id)
        os.makedirs(directory, exist_ok=True)
    return {"ok": True, "user": public_user(user), "token": token, "dataDir": directory}


def rotate_token(data_dir: str, user_id: str) -> dict:
    with _LOCK:
        registry = load_registry(data_dir)
        user = _find(registry, user_id)
        if user is None:
            return {"ok": False, "message": f"用户不存在：{user_id}"}
        token = new_token(user_id)
        user["tokenHash"] = hash_token(token)
        save_registry(data_dir, registry)
    return {"ok": True, "user": public_user(user), "token": token}


def delete_user(data_dir: str, user_id: str) -> dict:
    """删账号（保留目录作为归档）；至少留一个 admin。"""
    with _LOCK:
        registry = load_registry(data_dir)
        user = _find(registry, user_id)
        if user is None:
            return {"ok": False, "message": f"用户不存在：{user_id}"}
        admins = [item for item in registry["users"] if item.get("role") == "admin" and not item.get("disabled")]
        if user.get("role") == "admin" and len(admins) <= 1:
            return {"ok": False, "message": "不能删最后一个 admin。"}
        registry["users"] = [item for item in registry["users"] if item.get("id") != user_id]
        save_registry(data_dir, registry)
    return {"ok": True, "id": user_id}


def verify_token(data_dir: str, token: str) -> dict | None:
    """令牌 → 用户；禁用的账号视为无效。"""
    if not str(token or "").strip():
        return None
    digest = hash_token(token)
    try:
        registry = load_registry(data_dir)
    except (OSError, ValueError):
        return None
    for user in registry["users"]:
        if user.get("disabled"):
            continue
        if hmac.compare_digest(digest, str(user.get("tokenHash") or "")):
            return user
    return None


def set_user_token(data_dir: str, user_id: str, token: str) -> dict:
    """把令牌设为指定值（用于首次初始化密码）；不回显令牌。"""
    token = str(token or "")
    if len(token) < 6:
        return {"ok": False, "message": "密码/令牌至少 6 位。"}
    with _LOCK:
        registry = load_registry(data_dir)
        user = _find(registry, user_id)
        if user is None:
            return {"ok": False, "message": f"用户不存在：{user_id}"}
        user["tokenHash"] = hash_token(token)
        user["updatedAt"] = iso_now()
        save_registry(data_dir, registry)
    return {"ok": True, "user": public_user(user)}


def upsert_admin(data_dir: str, name: str, password: str) -> dict:
    """首次初始化 admin：不存在则创建，存在则更新密码（仅当无其他 admin 冲突时）。"""
    name = str(name or "admin").strip() or "admin"
    password = str(password or "")
    if len(password) < 6:
        return {"ok": False, "message": "管理员密码至少 6 位。"}
    with _LOCK:
        registry = load_registry(data_dir)
        admin = None
        for user in registry["users"]:
            if user.get("role") == "admin" and not user.get("disabled") and (user.get("name") == name or admin is None):
                admin = user
                if user.get("name") == name:
                    break
        if admin is None:
            created = create_user(data_dir, name, "admin")
            if not created.get("ok"):
                return created
            return set_user_token(data_dir, created["user"]["id"], password) | {"created": True, "name": name}
        # 更新已有 admin 的密码
        admin["name"] = name
        admin["tokenHash"] = hash_token(password)
        admin["updatedAt"] = iso_now()
        save_registry(data_dir, registry)
        return {"ok": True, "created": False, "user": public_user(admin), "name": name}


def ensure_admin(data_dir: str) -> dict:
    """空注册表时建一个 admin（首次启动打印一次令牌）。"""
    with _LOCK:
        registry = load_registry(data_dir)
        admins = [user for user in registry["users"] if user.get("role") == "admin"]
        if admins:
            return {"ok": True, "created": False}
        created = create_user(data_dir, "admin", "admin")
        return {"ok": True, "created": True, "user": created.get("user"), "token": created.get("token")}
