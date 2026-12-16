"""统一错误码与 HTTP 状态映射；所有路由抛 ApiError，由 app 顶层处理。"""

from __future__ import annotations

from typing import Any

from server.core.i18n import translate_error


ERROR_CODE_TO_HTTP_STATUS: dict[str, int] = {
    "invalid_argument": 400,
    "unauthorized": 401,
    "forbidden": 403,
    "not_found": 404,
    "conflict": 409,
    "internal": 500,
    # 空间 / 密钥 / 条目
    "space_required": 400,
    "space_not_found": 404,
    "space_not_writable": 409,
    "entry_not_found": 404,
    "skill_not_found": 404,
    "skill_corrupted": 409,
    "draft_exists": 409,
    "version_locked": 409,
    "no_open_draft": 400,
    "grants_required": 400,
    "key_grants_locked": 409,
    "key_expires_locked": 409,
    "quota_exceeded": 409,
    "entry_too_large": 400,
    "invalid_memory_access": 400,
    "invalid_storage_path": 400,
    "space_limit_reached": 409,
    "trash_path_required": 400,
    "trash_disabled": 409,
    "migration_failed": 500,
    # 认证 / 会话
    "invalid_credentials": 401,
    "too_many_attempts": 429,
    "password_wrong": 401,
    "password_required": 400,
    "session_not_found": 404,
    "session_busy": 409,
}

# 兼容旧调用：多数错误用语义名，未知码回退 500。
CODE_ALIASES = {
    "not_found": "not_found",
    "unauthorized": "unauthorized",
    "forbidden": "forbidden",
}


class ApiError(Exception):
    def __init__(self, code: str, message: str, *, status: int | None = None,
                 details: dict[str, Any] | None = None,
                 params: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status or ERROR_CODE_TO_HTTP_STATUS.get(code, 500)
        self.details = details
        self.params = params

    def payload(self, locale: str | None = None) -> dict[str, Any]:
        message = self.message
        if locale:
            translated = translate_error(self.code, locale, self.params)
            if translated:
                message = translated
        result: dict[str, Any] = {"ok": False, "error": self.code, "message": message}
        if self.details:
            result["details"] = self.details
        return result


def unauthorized(message: str = "需要认证") -> ApiError:
    return ApiError("unauthorized", message)


def forbidden(message: str = "无权访问") -> ApiError:
    return ApiError("forbidden", message)


def invalid_argument(message: str) -> ApiError:
    return ApiError("invalid_argument", message)


def not_found(message: str) -> ApiError:
    return ApiError("not_found", message)


def space_not_found(message: str = "空间不存在或无权访问") -> ApiError:
    return ApiError("space_not_found", message)


def space_required(message: str = "这把 key 关联了多个空间，请用 X-SG-MEM-Space 或 ?space= 指定本次操作的空间") -> ApiError:
    return ApiError("space_required", message)


def space_not_writable(message: str = "空间当前不可写") -> ApiError:
    return ApiError("space_not_writable", message)


def entry_not_found(message: str = "记忆不存在或不可见") -> ApiError:
    return ApiError("entry_not_found", message)


def skill_not_found(message: str = "技能不存在或未发布") -> ApiError:
    return ApiError("skill_not_found", message)


def skill_corrupted(message: str = "技能文件校验失败，请管理员检查") -> ApiError:
    return ApiError("skill_corrupted", message)
