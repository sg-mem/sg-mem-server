"""FastAPI app 工厂：middleware、统一错误处理、路由注册、MCP mount。"""

from __future__ import annotations

import logging
import os
import sys
from contextlib import asynccontextmanager
from typing import Any, Callable

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from server import __version__
from server.api import admin as admin_router
from server.api import auth
from server.api import client as client_router
from server.api import keys as keys_router
from server.api import me as me_router
from server.api import skills as skills_router
from server.api import space_contents as space_contents_router
from server.api import spaces as spaces_router
from server.api import ui
from server.core.errors import ApiError
from server.core.i18n import resolve_locale, translate_error
from server.jobs import scheduler
from server.mcp.sdk import create_mcp_server
from server.repositories import db
from server.repositories import observability


VERSION = __version__


def _legacy_guard(config: dict[str, Any]) -> None:
    """旧 users.json 未迁移时拒绝启动，避免半迁移。"""
    data_dir = config["data_dir"]
    registry_file = os.path.join(data_dir, "users.json")
    if not os.path.isfile(registry_file):
        return
    with db.connection(data_dir) as conn:
        migrated = db.get_meta(conn, "legacy_migrated")
    if migrated == "1":
        raise SystemExit(
            f"[memory] 检测到已迁移的旧注册表：{registry_file}。\n"
            "它只是迁移后的残留，可删除（或改名为 users.json.migrated）后重新启动。")
    raise SystemExit(
        f"[memory] 检测到旧数据（{registry_file}），但还没有 runtime.db。\n"
        "请先停服务并执行迁移（会建库、建初始空间、搬目录）：\n"
        f"  python3 server/tools/migrate_legacy.py --data-dir {data_dir} --dry-run\n"
        f"  python3 server/tools/migrate_legacy.py --data-dir {data_dir} --apply\n"
        "不要在服务运行中迁移。")


def create_app(config: dict[str, Any], *, restart: Callable[[], None] | None = None) -> FastAPI:
    os.makedirs(config["data_dir"], exist_ok=True)
    db.init_db(config["data_dir"])
    observability.configure(config["data_dir"])
    _legacy_guard(config)

    mcp_server = create_mcp_server()
    mcp_app = mcp_server.streamable_http_app()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        stop = None
        if os.environ.get("SG_MEM_SCHEDULER", "1").strip().lower() not in {"0", "false", "no", "off"}:
            stop = scheduler.start(app.state)
        try:
            async with mcp_server.session_manager.run():
                yield
        finally:
            if stop is not None:
                stop.set()

    app = FastAPI(title="sg-mem", description="本地记忆服务（FastAPI）",
                  version=VERSION, lifespan=lifespan)
    app.state.config = config
    app.state.sessions = auth.Sessions(ttl=auth.session_ttl(config))
    app.state.login_guard = auth.LoginGuard()
    app.state.restart = restart

    admins = []
    try:
        admins = [user for user in _all_users(config["data_dir"])
                  if user.get("role") == "admin" and user.get("status") == "active"]
    except Exception:
        admins = []
    if not admins:
        sys.stderr.write("[memory] 尚未初始化管理员，请打开 /admin 完成初始化。\n")

    app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_credentials=False,
                       allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE", "OPTIONS"],
                       allow_headers=["*"], expose_headers=["X-Request-ID", "X-Process-Time"])

    @app.middleware("http")
    async def csrf_origin_guard(request: Request, call_next):
        """后台写请求校验 Origin（防 CSRF / 登录 CSRF）；无 Origin 的脚本请求放行。"""
        if (request.method not in ("GET", "HEAD", "OPTIONS")
                and request.url.path.startswith("/admin/api/")):
            origin = (request.headers.get("origin") or "").strip()
            if origin:
                from urllib.parse import urlsplit
                origin_host = urlsplit(origin).netloc
                request_host = (request.headers.get("host") or "").strip()
                if not origin_host or origin_host.lower() != request_host.lower():
                    return JSONResponse({"ok": False, "error": "forbidden",
                                         "message": "跨站请求被拒绝"}, status_code=403)
        return await call_next(request)

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault("Content-Security-Policy", "frame-ancestors 'none'")
        response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        if request.url.path.startswith(("/admin/api/", "/api/v1/")):
            response.headers.setdefault("Cache-Control", "no-store")
        if request.url.scheme == "https":
            response.headers.setdefault("Strict-Transport-Security",
                                        "max-age=31536000; includeSubDomains")
        return response

    @app.middleware("http")
    async def mcp_auth(request: Request, call_next):
        if request.url.path.rstrip("/") == "/mcp":
            try:
                client_ctx = auth.resolve_client_identity(request, config)
            except ApiError as exc:
                return JSONResponse(exc.payload(), status_code=exc.status, headers={"WWW-Authenticate": "Bearer"})
            state = request.scope.setdefault("state", {})
            state["sg_mem_ctx"] = client_ctx
            state["sg_mem_config"] = config
            request.scope["path"] = "/mcp/"
        return await call_next(request)

    @app.exception_handler(ApiError)
    async def api_error_handler(_request: Request, exc: ApiError) -> JSONResponse:
        locale = resolve_locale(_request.headers, _request.query_params)
        return JSONResponse(exc.payload(locale), status_code=exc.status)

    @app.exception_handler(RequestValidationError)
    async def validation_handler(_request: Request, exc: RequestValidationError) -> JSONResponse:
        locale = resolve_locale(_request.headers, _request.query_params)
        message = translate_error("invalid_argument", locale) or "请求参数校验失败"
        return JSONResponse({"ok": False, "error": "invalid_argument",
                             "message": message, "details": exc.errors()},
                            status_code=400)

    @app.exception_handler(StarletteHTTPException)
    async def http_exception_handler(_request: Request, exc: StarletteHTTPException) -> JSONResponse:
        if exc.status_code == 404:
            return JSONResponse({"ok": False, "error": "not_found",
                                 "message": f"未知路由：{_request.url.path}"}, status_code=404)
        return JSONResponse({"ok": False, "error": "http_error", "message": str(exc.detail)},
                            status_code=exc.status_code)

    @app.exception_handler(Exception)
    async def general_error_handler(_request: Request, exc: Exception) -> JSONResponse:
        # 细节只写服务端日志，响应不再回传内部异常文本（可能含文件路径/实现细节）。
        logging.getLogger("sg-mem").exception("未处理异常 %s %s", _request.method,
                                             _request.url.path)
        return JSONResponse({"ok": False, "error": "internal", "message": "服务器内部错误"},
                            status_code=500)

    @app.get("/health", tags=["client"])
    async def health() -> JSONResponse:
        """公开轻量健康检查；只报运行状态，不读任何凭证。"""
        return JSONResponse({"ok": True, "version": VERSION})

    @app.get("/", include_in_schema=False)
    async def home() -> HTMLResponse:
        return HTMLResponse(ui.HOME_HTML)

    @app.get("/setup", include_in_schema=False)
    async def setup_redirect() -> RedirectResponse:
        return RedirectResponse("/admin", status_code=302)

    app.include_router(client_router.router)
    app.include_router(skills_router.router)
    app.include_router(skills_router.admin_router)
    app.include_router(keys_router.router)
    app.include_router(me_router.router)
    app.include_router(spaces_router.router)
    app.include_router(space_contents_router.router)
    app.include_router(admin_router.router)
    # SPA 挂载必须在 admin API 路由之后：/admin/{path} 的回退不能吞掉 /admin/api/*。
    ui.mount(app)
    app.mount("/mcp", mcp_app, name="mcp")

    return app


def _all_users(data_dir: str) -> list[dict[str, Any]]:
    from server.repositories import registry
    return registry.list_users(data_dir)
