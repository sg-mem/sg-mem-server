"""用户/会话/当前账号用例。"""

from __future__ import annotations

from typing import Any

from server.core.errors import ApiError, forbidden, invalid_argument
from server.core.i18n import normalize_locale
from server.repositories import registry
from server.repositories import storage
from server.services import setup


def has_admin(data_root: str) -> bool:
    try:
        return any(user.get("role") == "admin" and user.get("status") == "active"
                   for user in registry.list_users(data_root))
    except Exception:
        return False


def bootstrap_status(*, config: dict[str, Any]) -> dict[str, Any]:
    data_root = config["data_dir"]
    file_cfg = setup.read_service_config(data_root, config.get("config_path"))
    return {"ok": True, "hasAdmin": has_admin(data_root), "setupCompleted": setup.completed(file_cfg)}


def bootstrap_init_admin(*, config: dict[str, Any], body: dict[str, Any], is_loopback: bool) -> dict[str, Any]:
    if not is_loopback:
        raise forbidden("初始化管理员只允许回环地址访问")
    if has_admin(config["data_dir"]):
        raise forbidden("管理员已初始化，请直接登录")
    return setup.bootstrap_admin(config, str(body.get("name") or "admin"), str(body.get("password") or ""))


def login_user(*, data_root: str, body: dict[str, Any]) -> dict[str, Any]:
    return registry_login(data_root, str(body.get("name") or ""), str(body.get("password") or ""))


def registry_login(data_root: str, name: str, password: str) -> dict[str, Any]:
    # keep same behavior as auth.login used by router
    from server.api.auth import login as auth_login
    return auth_login(data_root, name, password)


def session_payload(*, config: dict[str, Any], ctx) -> dict[str, Any]:
    data_root = config["data_dir"]
    file_cfg = setup.read_service_config(data_root, config.get("config_path"))
    return {"ok": True, "hasAdmin": has_admin(data_root), "setupCompleted": setup.completed(file_cfg),
            "user": ctx.user if ctx else None, "expiresAt": ctx.expires_at if ctx else None}


def list_users(*, data_root: str) -> dict[str, Any]:
    return {"ok": True, "users": registry.list_users(data_root)}


def create_user(*, data_root: str, body: dict[str, Any], actor_user_id: str) -> dict[str, Any]:
    role = str(body.get("role") or "user")
    result = registry.create_user(data_root, str(body.get("name") or ""), role,
                                  password=str(body.get("password") or ""),
                                  nickname=str(body.get("nickname") or ""))
    space = result.get("space")
    if space:
        space_dir = storage.ensure_space_dir(space, data_root, registry.all_spaces(data_root))
        storage.ensure_member_dir(space_dir, result["user"]["id"])
    registry.audit(data_root, actor_kind="admin_session", actor_user_id=actor_user_id,
                   action="user.create", target=result["user"]["id"], detail={"role": role})
    return result


def _reject_username_change(data_root: str, user_id: str, body: dict[str, Any]) -> None:
    """用户名是全局唯一且不可修改的身份；改它一律拒绝，避免历史数据/目录归属漂移。"""
    current = registry.get_user(data_root, user_id)
    if current is None:
        return
    for field in ("name", "username"):
        if field in body and str(body.get(field) or "").strip() not in ("", current["name"]):
            raise invalid_argument("用户名不可修改")


def patch_user(*, data_root: str, user_id: str, body: dict[str, Any], actor_user_id: str) -> dict[str, Any]:
    _reject_username_change(data_root, user_id, body)
    if "status" in body or "disabled" in body:
        status = str(body.get("status") or ("disabled" if body.get("disabled") else "active"))
        registry.set_user_status(data_root, user_id, status, actor_user_id=actor_user_id)
    if "role" in body:
        registry.set_user_role(data_root, user_id, str(body.get("role")), actor_user_id=actor_user_id)
    if "nickname" in body:
        registry.set_user_nickname(data_root, user_id, str(body.get("nickname") or ""),
                                   actor_user_id=actor_user_id)
    return {"ok": True, "user": registry.get_user(data_root, user_id)}


def set_user_password(*, data_root: str, user_id: str, body: dict[str, Any], actor_user_id: str) -> dict[str, Any]:
    return registry.change_password(data_root, user_id, str(body.get("password") or ""), actor_user_id=actor_user_id)


def delete_user(*, data_root: str, user_id: str, actor_user_id: str) -> dict[str, Any]:
    from server.repositories import storage
    for space in registry.all_spaces(data_root):
        if space.get("ownerUserId") == user_id and space.get("status") == "trashed":
            storage.remove_space_backups(data_root, space["id"])
    return registry.delete_user(data_root, user_id, actor_user_id=actor_user_id)


def me_view(*, data_root: str, session) -> dict[str, Any]:
    spaces = registry.list_spaces(data_root, user_id=session.user_id, view="mine")
    keys = registry.list_keys(data_root, owner_id=session.user_id, status="active")
    return {"ok": True, "user": session.user, "isSystemAdmin": session.role == "admin",
            "spaces": spaces, "keyCount": len(keys)}


def set_my_nickname(*, data_root: str, session, body: dict[str, Any]) -> dict[str, Any]:
    result = registry.set_user_nickname(data_root, session.user_id,
                                         str((body or {}).get("nickname") or ""),
                                         actor_user_id=session.user_id)
    if session.user is not None:
        session.user["nickname"] = result["nickname"]
    return {"ok": True, "nickname": result["nickname"], "user": result["user"]}


def set_my_locale(*, data_root: str, session, body: dict[str, Any]) -> dict[str, Any]:
    raw = str((body or {}).get("locale") or "").strip()
    locale = normalize_locale(raw)
    if locale is None or locale != raw:
        raise invalid_argument("不支持的语言代码")
    registry.set_user_locale(data_root, session.user_id, locale)
    try:
        session.user["locale"] = locale
    except (TypeError, KeyError):
        pass
    registry.audit(data_root, actor_kind="admin_session", actor_user_id=session.user_id,
                   action="user.locale", target=session.user_id, detail={"locale": locale})
    return {"ok": True, "locale": locale}


def change_my_password(*, data_root: str, session, body: dict[str, Any]) -> dict[str, Any]:
    old = str(body.get("oldPassword") or "")
    new = str(body.get("password") or body.get("newPassword") or "")
    if not new:
        raise ApiError("password_required", "新密码不能为空")
    if not old:
        raise ApiError("password_required", "修改密码必须填写当前密码")
    if registry.verify_password(data_root, session.user["name"], old) is None:
        raise ApiError("password_wrong", "当前密码不正确")
    result = registry.change_password(data_root, session.user_id, new, actor_user_id=session.user_id)
    return {"ok": True, "message": "密码已更新；API key 不受影响", **result}
