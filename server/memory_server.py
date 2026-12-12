"""记忆服务：独立的后台 HTTP 服务（C/S 里的 S）。

启动示例::

    python3 server/memory_server.py --data-dir /data/ai/dsh/decision_library --port 31799

只监听回环地址（默认 127.0.0.1）。插件（DSH 侧）通过 REST 调用：
``/health`` + ``/api/memory/{write,read,edit,search,list,forget}`` + ``/api/decisions``。

配置优先级：命令行 > 环境变量 > 配置文件（``--config`` 或 ``<data-dir>/.state/service.json``）。
配置文件示例::

    {
      "host": "127.0.0.1",
      "port": 31799,
      "token": "",
      "embedding": {"enabled": false, "baseURL": "https://newapi.2sxo.com/v1",
                    "model": "bge-m3", "apiKeyEnv": "NEWAPI_WENDING_API_KEY"}
    }
"""

from __future__ import annotations

import argparse
import hmac
import ipaddress
import json
import os
import signal
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import urlparse

import capture
import distill
import agent
import embeddings
import mcp_http
import memory_store
import setup
import users
import webui
import search_store

VERSION = "0.3.0"
MAX_BODY = 1024 * 1024
DEFAULT_PORT = 31799


def default_config_path() -> str:
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
    return os.path.join(base, "sg-mem", "service.json")


def load_config_file(path: str | None) -> dict[str, Any]:
    """读 JSON 配置文件；坏文件直接报错，免得带病启动。"""
    if not path:
        return {}
    with open(path, "r", encoding="utf-8") as handle:
        parsed = json.load(handle)
    if not isinstance(parsed, dict):
        raise SystemExit(f"配置文件不是 JSON 对象：{path}")
    return parsed


def resolve_config(args: argparse.Namespace) -> dict[str, Any]:
    """命令行 / 环境 / 配置文件合并成最终配置。"""
    explicit_config = args.config or os.environ.get("DSH_MEMORY_CONFIG")
    config_path = os.path.abspath(os.path.expanduser(explicit_config)) if explicit_config else default_config_path()
    file_cfg: dict[str, Any] = {}
    if explicit_config:
        file_cfg = load_config_file(explicit_config)
    elif os.path.exists(config_path):
        file_cfg = load_config_file(config_path)
    # 兼容旧版：配置曾放在 <data_dir>/.state/service.json
    legacy_path = None
    data_dir = (args.data_dir or os.environ.get("DSH_MEMORY_DATA")
                or file_cfg.get("dataDir")
                or os.path.join(os.path.expanduser("~"), ".dsh", "memory-library"))
    if not file_cfg:
        legacy_path = os.path.join(os.path.abspath(os.path.expanduser(str(data_dir))), ".state", "service.json")
        if os.path.exists(legacy_path):
            file_cfg = load_config_file(legacy_path)
            config_path = legacy_path
    elif not explicit_config and not os.path.exists(config_path):
        # 已从别处拿到 file_cfg（不太会发生），保持 config_path
        pass
    # 若显式/默认配置存在但没写 dataDir，同时旧位置有 dataDir 配置，不覆盖；data_dir 以命令行/环境优先
    host = args.host or os.environ.get("DSH_MEMORY_HOST") or file_cfg.get("host") or "127.0.0.1"
    port = int(args.port or os.environ.get("DSH_MEMORY_PORT") or file_cfg.get("port") or DEFAULT_PORT)
    token = args.token if args.token is not None else (os.environ.get("DSH_MEMORY_TOKEN") or file_cfg.get("token") or "")
    admin_token = getattr(args, "admin_token", None)
    if admin_token is None:
        admin_token = os.environ.get("DSH_MEMORY_ADMIN_TOKEN") or file_cfg.get("adminToken") or ""
    multi_user = getattr(args, "multi_user", False) or os.environ.get("DSH_MEMORY_MULTIUSER", "").lower() in ("1", "true", "yes") or bool(file_cfg.get("multiUser"))
    embedding = file_cfg.get("embedding") if isinstance(file_cfg.get("embedding"), dict) else {}
    llm = file_cfg.get("llm") if isinstance(file_cfg.get("llm"), dict) else {}
    capture_cfg = file_cfg.get("capture") if isinstance(file_cfg.get("capture"), dict) else {}
    agent_cfg = file_cfg.get("agent") if isinstance(file_cfg.get("agent"), dict) else {}
    capture_cfg.setdefault("enabled", True)
    return {
        "host": str(host),
        "port": port,
        "data_dir": os.path.abspath(os.path.expanduser(str(data_dir))),
        "config_path": os.path.abspath(os.path.expanduser(str(config_path))),
        "token": str(token),
        "adminToken": str(admin_token),
        "multiUser": bool(multi_user),
        "embedding": embedding,
        "llm": llm,
        "agent": agent_cfg,
        "capture": capture_cfg,
    }


def json_bytes(payload: Any) -> bytes:
    return json.dumps(payload, ensure_ascii=False).encode("utf-8")


class MemoryHandler(BaseHTTPRequestHandler):
    """所有请求路由；服务端是单一写入者，写操作由 memory_store 内部串行。"""

    server_version = f"dsh-memory/{VERSION}"
    config: dict[str, Any] = {}

    def log_message(self, fmt: str, *args: Any) -> None:  # noqa: A003 - 基类签名
        if os.environ.get("DSH_MEMORY_QUIET") == "1":
            return
        sys.stderr.write("[memory] " + (fmt % args) + "\n")

    def _send_html(self, html: str) -> None:
        body = html.encode("utf-8")
        self.send_response(200)
        self.send_header("content-type", "text/html; charset=utf-8")
        self.send_header("content-length", str(len(body)))
        self.send_header("cache-control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _redirect(self, location: str) -> None:
        self.send_response(302)
        self.send_header("location", location)
        self.send_header("content-length", "0")
        self.end_headers()

    def _loopback(self) -> bool:
        """安装向导/安装 API 的访问范围：回环，或服务绑定到局域网时的私网来源。"""
        address = self.client_address[0] if self.client_address else ""
        if address in ("127.0.0.1", "::1", "::ffff:127.0.0.1") or address.startswith("127."):
            return True
        try:
            return ipaddress.ip_address(address).is_private
        except ValueError:
            return False

    def _setup_authorized(self) -> bool:
        token = self.config.get("setupToken") or ""
        header = self.headers.get("x-setup-token") or ""
        return token != "" and hmac.compare_digest(header, token)

    def _send(self, status: int, payload: Any, extra_headers: dict[str, str] | None = None) -> None:
        body = json_bytes(payload)
        self.send_response(status)
        self.send_header("content-type", "application/json; charset=utf-8")
        self.send_header("content-length", str(len(body)))
        for key, value in (extra_headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(body)

    def _bearer(self) -> str:
        header = self.headers.get("authorization") or ""
        if header.lower().startswith("bearer "):
            return header[7:].strip()
        return ""

    def _context(self) -> dict[str, Any] | None:
        """认证上下文：legacy（单用户）/ user（多用户账号）/ admin（静态管理令牌）。"""
        data_dir = self.config["data_dir"]
        if not self.config.get("multiUser"):
            token = self.config.get("token") or ""
            if token == "" or hmac.compare_digest(f"Bearer {token}", self.headers.get("authorization") or ""):
                return {"kind": "legacy", "dir": data_dir}
            return None
        bearer = self._bearer()
        admin_token = self.config.get("adminToken") or ""
        if admin_token and bearer and hmac.compare_digest(bearer, admin_token):
            return {"kind": "admin", "dir": data_dir}
        user = users.verify_token(data_dir, bearer)
        if user is None:
            return None
        claimed = (self.headers.get("x-sg-mem-user-id") or self.headers.get("x-sg-mem-user") or "").strip()
        if claimed and claimed != str(user.get("id")):
            return {"kind": "denied", "status": 403,
                    "message": "user_id 与令牌不匹配：user_id 必须是该令牌所属用户。"}
        directory = users.user_data_dir(data_dir, user["id"])
        os.makedirs(directory, exist_ok=True)
        if not os.path.exists(os.path.join(directory, "MEMORY.md")):
            memory_store.ensure_layout(directory)
        return {"kind": "user", "dir": directory, "user": user}

    @staticmethod
    def _is_admin(context: dict[str, Any] | None) -> bool:
        return bool(context) and (context.get("kind") == "admin" or (context.get("user") or {}).get("role") == "admin")

    def _body(self) -> dict[str, Any] | None:
        length = int(self.headers.get("content-length") or 0)
        if length <= 0 or length > MAX_BODY:
            return None
        try:
            parsed = json.loads(self.rfile.read(length).decode("utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError):
            return None
        return parsed if isinstance(parsed, dict) else None

    def _require_auth(self) -> dict[str, Any] | None:
        context = self._context()
        if context is not None:
            if context.get("kind") == "denied":
                self._send(int(context.get("status") or 403), {"ok": False, "error": "forbidden",
                                                               "message": context.get("message") or "无权访问"})
                return None
            return context
        if self.config.get("multiUser"):
            self._send(401, {"ok": False, "error": "unauthorized",
                             "message": "多用户模式：请在 Authorization: Bearer 里带用户令牌（管理员可在 /api/users 建账号）。"})
        else:
            self._send(401, {"ok": False, "error": "unauthorized"})
        return None

    def _route(self) -> str:
        return urlparse(self.path).path.rstrip("/") or "/"

    def do_OPTIONS(self) -> None:  # noqa: N802 - 基类签名
        self.send_response(204)
        self.send_header("access-control-allow-origin", "*")
        self.send_header("access-control-allow-headers", "content-type, authorization")
        self.send_header("access-control-allow-methods", "GET, POST, OPTIONS")
        self.end_headers()

    def _send_file(self, path: str, content_type: str) -> None:
        try:
            with open(path, "rb") as f:
                body = f.read()
        except OSError:
            self._send(404, {"ok": False, "error": "not found"})
            return
        self.send_response(200)
        self.send_header("content-type", content_type)
        self.send_header("content-length", str(len(body)))
        self.send_header("cache-control", "public, max-age=86400")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:  # noqa: N802 - 基类签名
        route = self._route()
        if route == "/static/bootstrap.min.css":
            static_path = os.path.join(os.path.dirname(__file__), "static", "bootstrap.min.css")
            self._send_file(static_path, "text/css; charset=utf-8")
            return
        if route == "/":
            self._send_html(webui.HOME_HTML)
            return
        if route == "/setup":
            self._redirect("/admin")
            return
        if route == "/setup_legacy_disabled":
            if not self._loopback():
                self._send(403, {"ok": False, "error": "安装向导只允许回环地址访问"})
                return
            if setup.completed(self.config):
                self._redirect("/admin")
                return
            html = webui.SETUP_HTML.replace("__SETUP_TOKEN__", str(self.config.get("setupToken") or ""))
            self._send_html(html)
            return
        if route == "/admin":
            self._send_html(webui.HTML)
            return
        if route == "/api/setup/status":
            if not self._loopback():
                self._send(403, {"ok": False, "error": "安装向导只允许回环地址访问"})
                return
            if not self._setup_authorized():
                self._send(403, {"ok": False, "error": "setupToken 无效"})
                return
            self._send(200, setup.status(self.config))
            return
        if route == "/health":
            self._health()
            return
        if route == "/api/bootstrap/status":
            data_dir = self.config["data_dir"]
            try:
                reg = users.load_registry(data_dir)
                admins = [u for u in reg.get("users", []) if u.get("role") == "admin" and not u.get("disabled")]
                has_admin = len(admins) > 0
            except Exception:
                has_admin = False
            file_cfg = setup.read_service_config(data_dir, self.config.get("config_path"))
            self._send(200, {"ok": True, "multiUser": bool(self.config.get("multiUser")), "hasAdmin": has_admin, "setupCompleted": setup.completed(file_cfg)})
            return
        if route == "/api/users":
            context = self._require_auth()
            if context is None:
                return
            if not self._is_admin(context):
                self._send(403, {"ok": False, "error": "forbidden", "message": "只有 admin 能管理用户。"})
                return
            try:
                self._send(200, {"ok": True, "multiUser": bool(self.config.get("multiUser")),
                                 "users": users.list_users(self.config["data_dir"])})
            except (OSError, ValueError) as exc:
                self._send(500, {"ok": False, "error": str(exc)})
            return
        self._send(404, {"ok": False, "error": f"未知路由：{route}"})

    def _health(self) -> None:
        """健康检查：多用户模式下不带令牌只报「需要认证」；带令牌报该用户统计。"""
        context = self._context()
        multi = bool(self.config.get("multiUser"))
        if multi and context is None:
            self._send(200, {"ok": True, "version": VERSION, "multiUser": True, "auth": "required",
                             "counts": {}, "embedding": {}, "capture": {"lines": 0, "files": 0}},
                       {"access-control-allow-origin": "*"})
            return
        data_dir = context["dir"] if context is not None else self.config["data_dir"]
        ready, reason = embeddings.embedding_ready(self.config.get("embedding") or {})
        try:
            entries = memory_store.scan_entries(data_dir)
            counts: dict[str, int] = {}
            for entry in entries:
                counts[entry["type"]] = counts.get(entry["type"], 0) + 1
            capture_stats = capture.count_captures(data_dir)
            ok = True
            error = None
        except Exception as exc:  # noqa: BLE001 - health 不抛
            counts, capture_stats, ok, error = {}, {"lines": 0, "files": 0}, False, str(exc)
        agent_enabled, agent_reason = agent.ready(self.config)
        payload = {
            "ok": ok,
            "version": VERSION,
            "agent": {"enabled": agent_enabled, "model": agent.resolve_agent_config(self.config).get("model"), "reason": agent_reason},
            "multiUser": multi,
            "dataDir": data_dir,
            "counts": counts,
            "embedding": {"enabled": bool(self.config.get("embedding", {}).get("enabled")), "ready": ready, "reason": reason},
            "capture": capture_stats,
            "error": error,
        }
        if context is not None and context.get("user"):
            payload["user"] = users.public_user(context["user"])
        self._send(200, payload, {"access-control-allow-origin": "*"})

    def do_POST(self) -> None:  # noqa: N802 - 基类签名
        route = self._route()
        if route.startswith("/api/setup/"):
            self._setup_post(route)
            return
        context = self._require_auth()
        if context is None:
            return
        if route == "/mcp":
            body = self._body()
            if body is None:
                self._send(400, {"ok": False, "error": "请求体必须是 JSON-RPC 对象"})
                return
            response, status = mcp_http.handle(context["dir"], body, self.config)
            if response is None:
                self._send(status, {})
            else:
                self._send(status, response)
            return
        if route == "/api/users":
            self._users_post(context)
            return
        if not route.startswith("/api/"):
            self._send(404, {"ok": False, "error": f"未知路由：{route}"})
            return
        body = self._body()
        if body is None:
            self._send(400, {"ok": False, "error": "请求体必须是 JSON 对象（≤1 MiB）"})
            return
        if route == "/api/bootstrap/init-admin":
            data_dir = self.config["data_dir"]
            try:
                reg = users.load_registry(data_dir)
                admins = [u for u in reg.get("users", []) if u.get("role") == "admin" and not u.get("disabled")]
            except Exception:
                admins = []
            if admins:
                self._send(403, {"ok": False, "error": "管理员已初始化，请直接登录"})
                return
            name = str(body.get("name") or "admin").strip() or "admin"
            password = str(body.get("password") or "")
            result = users.upsert_admin(data_dir, name, password)
            if not result.get("ok"):
                self._send(400, result)
                return
            self._send(200, {"ok": True, "message": "管理员已创建，请使用该密码登录"})
            return
        try:
            payload = self._dispatch(route, body, context)
        except Exception as exc:  # noqa: BLE001 - 统一 500
            self._send(500, {"ok": False, "error": str(exc)})
            return
        if payload is None:
            self._send(404, {"ok": False, "error": f"未知路由：{route}"})
            return
        self._send(200 if payload.get("ok") is not False else 400, payload)

    def _setup_post(self, route: str) -> None:
        """安装期 API：回环 + setupToken；完成后只读状态。"""
        if not self._loopback():
            self._send(403, {"ok": False, "error": "安装向导只允许回环地址访问"})
            return
        if not self._setup_authorized():
            self._send(403, {"ok": False, "error": "setupToken 无效（重启服务后页面令牌会更新，请重新打开 /admin）"})
            return
        body = self._body()
        if body is None:
            self._send(400, {"ok": False, "error": "请求体必须是 JSON 对象"})
            return
        try:
            if route == "/api/setup/status":
                self._send(200, setup.status(self.config))
                return
            if route == "/api/setup/test":
                kind = str(body.get("kind") or "")
                payload = body.get("config") if isinstance(body.get("config"), dict) else {}
                self._send(200, setup.probe(kind, payload, self.config))
                return
            if route == "/api/setup/apply":
                self._send(200, setup.apply_setup(self.config, body))
                return
            if route == "/api/setup/restart":
                restart_self(self.server)
                self._send(200, {"ok": True, "message": "服务正在重启…"})
                return
            if route == "/api/setup/selfcheck":
                self._send(200, setup.selfcheck(self.config["data_dir"], self.config))
                return
        except Exception as exc:  # noqa: BLE001
            self._send(500, {"ok": False, "error": str(exc)})
            return
        self._send(404, {"ok": False, "error": f"未知路由：{route}"})

    def _users_post(self, context: dict[str, Any]) -> None:
        """管理用户：create / delete / rotate（仅 admin）。"""
        if not self._is_admin(context):
            self._send(403, {"ok": False, "error": "forbidden", "message": "只有 admin 能管理用户。"})
            return
        body = self._body()
        if body is None:
            self._send(400, {"ok": False, "error": "请求体必须是 JSON 对象"})
            return
        action = str(body.get("action") or "create")
        base = self.config["data_dir"]
        try:
            if action == "create":
                result = users.create_user(base, str(body.get("name") or ""), str(body.get("role") or "user"))
                if result.get("ok") and result.get("dataDir"):
                    memory_store.ensure_layout(result["dataDir"])
            elif action == "delete":
                result = users.delete_user(base, str(body.get("id") or ""))
            elif action == "rotate":
                result = users.rotate_token(base, str(body.get("id") or ""))
            else:
                self._send(400, {"ok": False, "message": f"未知 action：{action}（create/delete/rotate）"})
                return
        except (OSError, ValueError) as exc:
            self._send(500, {"ok": False, "error": str(exc)})
            return
        self._send(200 if result.get("ok") is not False else 400, result)

    def _dispatch(self, route: str, body: dict[str, Any], context: dict[str, Any]) -> dict[str, Any] | None:
        data_dir = context["dir"]
        if route == "/api/memory/write":
            return memory_store.write_entry(data_dir, body)
        if route == "/api/memory/read":
            uri = str(body.get("uri") or "")
            entry = memory_store.read_entry(data_dir, uri)
            if entry is None:
                return {"ok": False, "message": f"记忆不存在或路径不合法：{uri}"}
            return {
                "ok": True,
                "uri": entry["uri"],
                "type": entry["type"],
                "title": entry["title"],
                "tags": entry["tags"],
                "created": entry["created"],
                "updated": entry["updated"],
                "source": entry["source"],
                "confidence": entry["confidence"],
                "links": entry["links"],
                "content": entry["body"],
            }
        if route == "/api/memory/edit":
            return memory_store.edit_entry(data_dir, body)
        if route == "/api/memory/search":
            return search_store.search(data_dir, body, self.config.get("embedding") or {})
        if route == "/api/memory/list":
            return memory_store.list_entries(data_dir, body)
        if route == "/api/memory/forget":
            if body.get("confirm") is not True:
                return {"ok": False, "message": "删除必须显式传 confirm: true。"}
            return memory_store.forget_entry(data_dir, body)
        if route == "/api/memory/overview":
            return memory_store.render_overview(data_dir)
        if route == "/api/memory/query":
            return agent.memory_query(data_dir, body, self.config)
        if route in ("/api/decision/solve", "/api/decision/ask"):
            return agent.decide(data_dir, body, self.config)
        if route == "/api/decision/answer":
            return agent.record_answer(data_dir, body)
        if route == "/api/decisions":
            return memory_store.write_decision(data_dir, body)
        if route == "/api/admin/config":
            if not self._is_admin(context):
                return {"ok": False, "error": "forbidden", "message": "只有 admin 能修改配置。"}
            if body.get("action") == "read":
                return setup.status(self.config)
            return setup.apply_setup(self.config, body)
        if route == "/api/admin/restart":
            if not self._is_admin(context):
                return {"ok": False, "error": "forbidden", "message": "只有 admin 能重启服务。"}
            restart_self(self.server)
            return {"ok": True, "message": "服务正在重启…"}
        if route == "/api/capture":
            return capture.store_capture(data_dir, body, self.config.get("capture") or {}, self.config.get("llm") or {})
        if route == "/api/distill":
            text = str(body.get("text") or "")
            if text.strip() == "":
                return {"ok": False, "message": "text 不能为空。"}
            llm_config = {**(self.config.get("llm") or {}), "data_dir": data_dir}
            return distill.distill(text, llm_config, source=str(body.get("source") or "api"), max_entries=int(body.get("max") or 8))
        return None


def _snapshot_mtimes(root: str) -> dict[str, float]:
    snap: dict[str, float] = {}
    for dirpath, dirnames, files in os.walk(root):
        dirnames[:] = [d for d in dirnames if d != "__pycache__" and not d.startswith(".")]
        for name in files:
            if name.endswith((".pyc", ".pyo", ".tmp")) or name.startswith("."):
                continue
            path = os.path.join(dirpath, name)
            try:
                snap[path] = os.path.getmtime(path)
            except OSError:
                pass
    return snap


def start_auto_restart(server: ThreadingHTTPServer, watch_dir: str, interval: float = 2.0) -> None:
    """监视代码/静态资源变更，发现变化后自动重启进程（让代码修改自动生效）。"""
    if os.environ.get("SG_MEM_AUTO_RESTART", "1").strip().lower() in {"0", "false", "no", "off"}:
        return
    baseline = _snapshot_mtimes(watch_dir)

    def _loop() -> None:
        nonlocal baseline
        while True:
            time.sleep(interval)
            try:
                current = _snapshot_mtimes(watch_dir)
            except Exception:
                continue
            if current == baseline:
                continue
            # debounce：等待写入落盘
            time.sleep(0.8)
            try:
                settled = _snapshot_mtimes(watch_dir)
            except Exception:
                settled = current
            if settled != current:
                baseline = settled
                continue
            changed = sorted(set(current.keys()) ^ set(baseline.keys()))
            changed += sorted(p for p in current.keys() & baseline.keys() if current[p] != baseline[p])
            sample = ", ".join(os.path.basename(p) for p in changed[:5]) or "files"
            sys.stderr.write(f"[memory] 检测到代码变更（{sample}），自动重启中...\n")
            sys.stderr.flush()
            # 不调用 shutdown()：避免 main() 的 serve_forever() 正常返回导致进程退出而非重启。
            # execv 会替换整个进程；显式关闭监听 socket 以便新进程绑定。
            try:
                server.server_close()
            except Exception:
                pass
            os.execv(sys.executable, [sys.executable] + sys.argv)

    threading.Thread(target=_loop, daemon=True, name="sg-mem-auto-restart").start()


def restart_self(server: ThreadingHTTPServer) -> None:
    """重启当前服务进程（尽力保留原命令行）。"""
    def _do() -> None:
        time.sleep(0.3)  # 让 HTTP 响应先发出
        sys.stderr.write("[memory] 收到重启请求，正在重启...\n")
        sys.stderr.flush()
        # 不调用 shutdown()：避免 main() 正常退出；execv 替换进程即完成重启。
        try:
            server.server_close()
        except Exception:
            pass
        os.execv(sys.executable, [sys.executable] + sys.argv)
    threading.Thread(target=_do, daemon=True).start()


def serve(config: dict[str, Any], on_ready: "callable | None" = None) -> ThreadingHTTPServer:
    """建库并启动服务（供 main 与测试复用）。"""
    memory_store.ensure_layout(config["data_dir"])
    config.setdefault("setupToken", setup.new_setup_token())
    MemoryHandler.config = config
    if config.get("multiUser"):
        try:
            registry = users.load_registry(config["data_dir"])
            admins = [u for u in registry.get("users", []) if u.get("role") == "admin" and not u.get("disabled")]
            if not admins:
                sys.stderr.write("[memory] 多用户模式：尚未初始化管理员，请打开 /admin 完成初始化。\n")
        except Exception:
            pass
    server = ThreadingHTTPServer((config["host"], config["port"]), MemoryHandler)
    server.daemon_threads = True
    if on_ready is not None:
        on_ready(server)
    return server


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="dsh 记忆服务（独立后台进程）")
    parser.add_argument("--data-dir", default=None, help="记忆库目录")
    parser.add_argument("--host", default=None, help="监听地址，默认 127.0.0.1")
    parser.add_argument("--port", type=int, default=None, help="监听端口，默认 31799")
    parser.add_argument("--token", default=None, help="访问令牌（也可用 DSH_MEMORY_TOKEN）")
    parser.add_argument("--multi-user", action="store_true", help="开启多用户（每用户独立记忆库）")
    parser.add_argument("--admin-token", default=None, help="静态管理令牌（仅 /api/users 用）")
    parser.add_argument("--config", default=None, help="JSON 配置文件路径")
    args = parser.parse_args(argv)
    config = resolve_config(args)
    server = serve(config)
    watch_dir = os.path.dirname(os.path.abspath(__file__))
    start_auto_restart(server, watch_dir)
    host, port = server.server_address[:2]
    print(f"dsh memory service listening on http://{host}:{port} (data={config['data_dir']}, auto-restart=on)", flush=True)

    def stop(*_signal: Any) -> None:  # noqa: ARG001
        threading.Thread(target=server.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    try:
        server.serve_forever()
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
