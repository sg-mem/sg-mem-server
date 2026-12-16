"""鉴权：后台登录 session（所有用户）与 client API key（空间绑定）。

两域严格隔离：session 不能调 client API，key 不能调后台 API。
认证只回答「是谁、持有什么」；授权统一交给 ``access`` / ``authorize_space_action``。
"""

from __future__ import annotations

import secrets
import threading
import time
from dataclasses import dataclass
from typing import Any

from fastapi import Request

from server.core.errors import ApiError, forbidden, space_not_found, unauthorized
from server.domain import access
from server.repositories import registry
from server.repositories import storage
from server.repositories.registry import ADMIN_ROLES


SESSION_TTL = 8 * 60 * 60
ADMIN_COOKIE = "sg_mem_admin"


@dataclass
class SessionContext:
    user_id: str
    role: str
    expires_at: float
    session_id: str
    user: dict[str, Any]


class LoginGuard:
    """登录失败限流：同一 (客户端地址, 用户名) 在窗口内失败过多时暂时拒绝。

    只做内存计数；重启服务或成功登录后清零。按 IP+用户名分桶，避免攻击者
    用别的地址把某个账号全局锁死。
    """

    def __init__(self, *, max_failures: int = 5, window_seconds: float = 300.0) -> None:
        self.max_failures = max(1, int(max_failures))
        self.window_seconds = max(1.0, float(window_seconds))
        self._lock = threading.RLock()
        self._fails: dict[tuple[str, str], list[float]] = {}

    def _prune(self, key: tuple[str, str], now: float) -> list[float]:
        stamps = [stamp for stamp in self._fails.get(key, [])
                  if now - stamp < self.window_seconds]
        if stamps:
            self._fails[key] = stamps
        else:
            self._fails.pop(key, None)
        return stamps

    def retry_after(self, key: tuple[str, str]) -> int:
        """锁定中返回需要等待的秒数；否则返回 0。"""
        now = time.time()
        with self._lock:
            stamps = self._prune(key, now)
            if len(stamps) < self.max_failures:
                return 0
            return max(1, int(self.window_seconds - (now - stamps[0])))

    def fail(self, key: tuple[str, str]) -> None:
        now = time.time()
        with self._lock:
            if len(self._fails) > 10_000:
                for stale_key in list(self._fails):
                    self._prune(stale_key, now)
            stamps = self._prune(key, now)
            stamps.append(now)
            self._fails[key] = stamps

    def success(self, key: tuple[str, str]) -> None:
        with self._lock:
            self._fails.pop(key, None)


class Sessions:
    """内存 session；重启即失效，不落盘。"""

    def __init__(self, ttl: float = SESSION_TTL) -> None:
        self.ttl = ttl
        self._lock = threading.RLock()
        self._sessions: dict[str, dict[str, Any]] = {}

    def create(self, user_id: str) -> tuple[str, float]:
        token = secrets.token_urlsafe(32)
        expires = time.time() + self.ttl
        with self._lock:
            self._sessions[token] = {"user_id": user_id, "expires": expires}
        return token, expires

    def lookup(self, token: str) -> dict[str, Any] | None:
        if not token:
            return None
        with self._lock:
            record = self._sessions.get(token)
            if record is None:
                return None
            if float(record.get("expires") or 0) < time.time():
                del self._sessions[token]
                return None
            return dict(record)

    def revoke(self, token: str) -> None:
        with self._lock:
            self._sessions.pop(token, None)

    def revoke_user(self, user_id: str, *, keep_token: str | None = None) -> int:
        with self._lock:
            doomed = [token for token, record in self._sessions.items()
                      if record.get("user_id") == user_id and token != keep_token]
            for token in doomed:
                del self._sessions[token]
            return len(doomed)


def extract_bearer(request: Request) -> str:
    header = request.headers.get("authorization") or ""
    if header.lower().startswith("bearer "):
        return header[7:].strip()
    return ""


def extract_space_id(request: Request) -> str:
    """只从请求头 / URL 查询串取空间；**不读请求体**。"""
    header = (request.headers.get("x-sg-mem-space")
              or request.headers.get("x-sg-mem-space-id") or "").strip()
    if header:
        return header
    query = request.query_params.get("space") if request.query_params else None
    return str(query or "").strip()


def is_loopback(request: Request) -> bool:
    """严格回环地址校验。

    不能用 ``ipaddress.ip_address(...).is_private``：那会把 10/8、172.16/12、
    192.168/16 等局域网地址也判为可初始化管理员。
    """
    import ipaddress

    address = request.client.host if request.client else ""
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return False
    mapped = getattr(ip, "ipv4_mapped", None)
    if mapped is not None:
        ip = mapped
    return bool(ip.is_loopback)


def session_ttl(config: dict[str, Any]) -> float:
    auth = config.get("auth") if isinstance(config.get("auth"), dict) else {}
    try:
        hours = float(auth.get("sessionTtlHours") or 8)
    except (TypeError, ValueError):
        hours = 8
    return max(0.5, min(hours, 24 * 30)) * 3600


def login(data_root: str, name: str, password: str) -> dict[str, Any]:
    user = registry.verify_password(data_root, name, password)
    if user is None:
        raise ApiError("invalid_credentials", "账号或密码错误，或账号已禁用")
    registry.touch_login(data_root, user["id"])
    registry.audit(data_root, actor_kind="admin_session", actor_user_id=user["id"],
                   action="auth.login", target=user["id"])
    return user


def _session_token(request: Request) -> str:
    return request.cookies.get(ADMIN_COOKIE) or extract_bearer(request)


def try_session(request: Request) -> SessionContext | None:
    record = request.app.state.sessions.lookup(_session_token(request))
    if record is None:
        return None
    data_root = request.app.state.config["data_dir"]
    user = registry.get_user(data_root, str(record.get("user_id") or ""))
    if user is None or user.get("status") != "active":
        return None
    return SessionContext(user_id=user["id"], role=user["role"],
                          expires_at=float(record.get("expires") or 0),
                          session_id=_session_token(request), user=user)


def require_session(request: Request) -> SessionContext:
    ctx = try_session(request)
    if ctx is None:
        raise unauthorized("管理后台需要登录：请 POST /admin/api/auth/login")
    return ctx


def require_system_admin(request: Request) -> SessionContext:
    ctx = require_session(request)
    if ctx.role != "admin":
        raise forbidden("需要系统管理员权限")
    return ctx


# 兼容旧依赖名（测试/内部仍可 import）。
require_admin = require_session


def _space_or_404(data_root: str, space_id: str) -> dict[str, Any]:
    space = registry.get_space(data_root, space_id)
    if space is None or space.get("status") == "trashed":
        raise space_not_found()
    return space


def _ensure_dirs(space: dict[str, Any], data_root: str) -> str:
    spaces = registry.all_spaces(data_root)
    space_dir = storage.ensure_space_dir(space, data_root, spaces)
    return space_dir


def resolve_client_identity(request: Request, config: dict[str, Any]) -> access.SpaceIdentity:
    """Bearer key → 空间 → 成员 → ClientContext（SpaceIdentity）。"""
    data_root = str(config["data_dir"])
    bearer = extract_bearer(request)
    if not bearer:
        raise unauthorized("缺少 Authorization: Bearer <API key>")
    verified = registry.verify_key(data_root, bearer)
    if verified is None:
        raise unauthorized("API key 无效、已过期、已撤销，或所属账号已禁用")
    key = verified["key"]
    user = verified["user"]
    grants: dict[str, str] = verified["grants"]

    requested = extract_space_id(request)
    if requested:
        if requested not in grants:
            raise space_not_found()
        space_id = requested
    elif len(grants) == 1:
        space_id = next(iter(grants))
    elif len(grants) == 0:
        raise space_not_found("这把 key 没有关联任何空间；请在后台新建 key")
    else:
        raise ApiError("space_required",
                       "这把 key 关联了多个空间，请用 X-SG-MEM-Space 或 ?space= 指定本次操作的空间")

    space = _space_or_404(data_root, space_id)
    member = registry.member_of(data_root, space_id, user["id"])
    if member is None:
        raise space_not_found()
    permission = grants.get(space_id, "read")
    if permission == "write" and space.get("status") != "active":
        raise ApiError("space_not_writable", "空间当前不是 active，暂不能写")
    role = member["role"]
    if permission == "write" and not registry.role_can_write(role):
        raise forbidden(f"你在该空间是 {role}，不能通过这把 key 写入")

    space_dir = _ensure_dirs(space, data_root)
    storage.ensure_member_dir(space_dir, user["id"])
    identity = access.build_identity(
        user_id=user["id"], user_name=user["name"], space=space, space_dir=space_dir,
        role=role, memory_access=member["memoryAccess"], permission=permission,
        is_system_admin=False, kind="key", key_id=key["id"], grants=grants,
        member_ids=[item["userId"] for item in registry.list_members(data_root, space_id)])
    identity.user = user
    registry.touch_key(data_root, key["id"])
    return identity


def resolve_space_scope(request: Request, space_id: str) -> access.SpaceIdentity:
    """后台空间级接口：session + 成员关系；系统管理员放行。"""
    ctx = require_session(request)
    config = request.app.state.config
    data_root = str(config["data_dir"])
    space = _space_or_404(data_root, space_id)
    if ctx.role == "admin":
        role, memory_access, is_admin = "owner", "all", True
    else:
        member = registry.member_of(data_root, space_id, ctx.user_id)
        if member is None:
            raise space_not_found()
        role, memory_access, is_admin = member["role"], member["memoryAccess"], False
    space_dir = _ensure_dirs(space, data_root)
    storage.ensure_member_dir(space_dir, ctx.user_id)
    identity = access.build_identity(
        user_id=ctx.user_id, user_name=ctx.user["name"], space=space, space_dir=space_dir,
        role=role, memory_access=memory_access,
        permission="write" if (is_admin or registry.role_can_write(role)) else "read",
        is_system_admin=is_admin, kind="session",
        member_ids=[item["userId"] for item in registry.list_members(data_root, space_id)])
    identity.user = ctx.user
    return identity


def resolve_admin_space(request: Request) -> access.SpaceIdentity:
    """后台记忆接口的「当前空间」：显式头/参数，或唯一可见空间。"""
    ctx = require_session(request)
    data_root = str(request.app.state.config["data_dir"])
    requested = extract_space_id(request)
    if not requested:
        spaces = registry.list_spaces(data_root, user_id=ctx.user_id,
                                      view="mine" if ctx.role != "admin" else "all")
        active = [space for space in spaces if space.get("status") != "trashed"]
        if len(active) == 1:
            requested = active[0]["id"]
        elif not active:
            raise space_not_found("当前没有可用的空间")
        else:
            raise ApiError("space_required", "你属于多个空间，请先选择当前空间")
    return resolve_space_scope(request, requested)


def require_client(request: Request) -> access.SpaceIdentity:
    return resolve_client_identity(request, request.app.state.config)


def space_role_can_manage(role: str) -> bool:
    return role in ADMIN_ROLES
