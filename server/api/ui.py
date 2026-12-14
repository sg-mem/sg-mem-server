"""管理台前端托管：``/admin`` 提供构建好的 Vue SPA（源码在 ``web/``）。

产物目录优先级：

1. 环境变量 ``SG_MEM_WEB_DIR`` 指向的目录；
2. ``server/static/admin/``（``web/`` 构建默认输出到这里，镜像构建也会拷入）。

没有产物时 ``/admin`` 返回 503 + 构建提示页；client API、MCP 与 ``/health`` 不受影响。
"""

from __future__ import annotations

import os
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse, HTMLResponse

from server.core.errors import not_found
from server.core.paths import WEB_ADMIN_DIR


WEB_DIR_ENV = "SG_MEM_WEB_DIR"

MISSING_HTML = """<!doctype html>
<html lang="zh-CN">
<head><meta charset="utf-8"><title>sg-mem 管理台 · 前端未构建</title>
<style>
 body { margin:0; font:15px/1.7 -apple-system,"PingFang SC","Microsoft YaHei",sans-serif; background:#f6f7fb; color:#1f2937; }
 main { max-width:720px; margin:64px auto; padding:32px; background:#fff; border:1px solid #e5e7ef; border-radius:14px; }
 code, pre { font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace; }
 pre { background:#f8fafc; border:1px solid #e5e7ef; border-radius:10px; padding:14px; overflow:auto; }
 h1 { font-size:20px; margin:0 0 12px; }
 .muted { color:#6b7280; }
</style></head>
<body><main>
<h1>sg-mem 管理台 · 前端尚未构建</h1>
<p>服务已运行，但这个部署里没有管理台 SPA 产物。构建一次即可：</p>
<pre>cd web
npm ci
npm run build   # 产物输出到 server/static/admin/</pre>
<p class="muted">也可以设置环境变量 <code>SG_MEM_WEB_DIR</code> 指向已有的构建目录，然后重启服务。
client API（<code>/api/v1/*</code>）、MCP（<code>/mcp</code>）与 <code>/health</code> 不受影响。</p>
</main></body></html>"""


def resolve_web_dir() -> Path | None:
    """解析 SPA 产物目录；没有 ``index.html`` 时返回 ``None``。"""
    configured = os.environ.get(WEB_DIR_ENV, "").strip()
    root = (Path(configured).expanduser() if configured
            else WEB_ADMIN_DIR)
    return root.resolve() if (root / "index.html").is_file() else None


def mount(app: FastAPI) -> Path | None:
    """把 SPA 挂到 ``/admin``；**必须在 admin API 路由注册之后调用**。

    - ``/admin``、``/admin/`` 返回 ``index.html``（no-store）；
    - ``/admin/assets/*`` 返回带哈希的静态文件（长期缓存）；
    - 其余 ``/admin/<深链>`` 回退 ``index.html``，由前端路由解析；
    - ``/admin/api/*`` 的未知 GET 保持 404 JSON，不被回退吞掉。
    """
    root = resolve_web_dir()
    if root is None:
        @app.get("/admin", include_in_schema=False)
        @app.get("/admin/", include_in_schema=False)
        async def admin_missing() -> HTMLResponse:
            return HTMLResponse(MISSING_HTML, status_code=503)

        return None

    root_str = str(root)
    index = root / "index.html"
    no_store = {"Cache-Control": "no-store"}
    immutable = {"Cache-Control": "public, max-age=31536000, immutable"}

    def respond(path: Path, headers: dict[str, str]) -> FileResponse:
        return FileResponse(str(path), headers=headers)

    @app.get("/admin", include_in_schema=False)
    @app.get("/admin/", include_in_schema=False)
    async def admin_index() -> FileResponse:
        return respond(index, no_store)

    @app.get("/admin/{path:path}", include_in_schema=False)
    async def admin_asset(path: str) -> FileResponse:
        if path.startswith("api/"):
            raise not_found(f"未知路由：/admin/{path}")
        requested = (root / path).resolve()
        if str(requested).startswith(root_str + os.sep) and requested.is_file():
            return respond(requested, immutable if path.startswith("assets/") else no_store)
        if path.startswith("assets/"):
            raise not_found(f"前端资源不存在：/admin/{path}")
        return respond(index, no_store)  # 深链接回退，交给前端路由

    return root


HOME_HTML = r'''<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>sg-mem · 简单记忆</title>
<style>
  :root {
    --bg:#f6f7fb; --panel:#ffffff; --line:#e5e7ef; --text:#1f2937; --muted:#6b7280;
    --accent:#2563eb; --accent-soft:#eff6ff; --radius:14px;
    --shadow:0 1px 2px rgba(15,23,42,.04), 0 8px 24px rgba(15,23,42,.05);
  }
  * { box-sizing:border-box; }
  body { margin:0; font:15px/1.75 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,"PingFang SC","Hiragino Sans GB","Microsoft YaHei",sans-serif; background:var(--bg); color:var(--text); }
  .wrap { max-width:960px; margin:0 auto; padding:56px 24px 72px; }
  .hero { margin-bottom:28px; }
  .badge { display:inline-block; padding:4px 10px; border-radius:999px; background:var(--accent-soft); color:var(--accent); font-size:12px; font-weight:600; margin-bottom:14px; border:1px solid #bfdbfe; }
  h1 { margin:0 0 10px; font-size:40px; line-height:1.2; letter-spacing:.2px; }
  .sub { color:var(--muted); margin:0 0 18px; font-size:18px; }
  .lead { font-size:16px; color:#374151; max-width:780px; }
  .actions { display:flex; gap:12px; flex-wrap:wrap; margin:24px 0 8px; }
  .btn-main { display:inline-block; padding:10px 18px; border-radius:10px; text-decoration:none; font-weight:600; border:1px solid #d1d5db; color:var(--text); background:#fff; }
  .btn-main.primary { background:var(--accent); border-color:var(--accent); color:#fff; }
  .btn-main:hover { text-decoration:none; filter:brightness(.98); }
  .cards { display:grid; grid-template-columns:repeat(auto-fit,minmax(240px,1fr)); gap:16px; margin:30px 0; }
  .card-link { display:block; padding:20px; border:1px solid var(--line); border-radius:var(--radius); background:var(--panel); color:inherit; text-decoration:none; box-shadow:var(--shadow); transition:.15s ease; }
  .card-link:hover { border-color:#93c5fd; transform:translateY(-1px); text-decoration:none; color:inherit; }
  .card-link h3 { margin:0 0 8px; font-size:17px; color:var(--accent); }
  .card-link p { margin:0; color:var(--muted); font-size:14px; line-height:1.7; }
  h2 { font-size:20px; margin:34px 0 12px; }
  code, pre { font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace; }
  code { background:#f3f4f6; padding:2px 6px; border-radius:6px; font-size:.92em; }
  pre { background:#f8fafc; color:#1f2937; border:1px solid var(--line); border-radius:12px; padding:16px; overflow:auto; font-size:13px; line-height:1.7; }
  pre code { background:transparent; padding:0; }
  .muted { color:var(--muted); }
  a { color:var(--accent); }
  ul { padding-left:20px; margin:10px 0; }
  li { margin:6px 0; }
  .footer { margin-top:36px; padding-top:18px; border-top:1px solid var(--line); color:var(--muted); font-size:13px; }
</style>
</head>
<body>
  <div class="wrap">
    <div class="hero">
      <span class="badge">Simple Agent Memory</span>
      <h1>sg-mem</h1>
      <p class="sub">给 Agent 用的本地记忆服务</p>
      <p class="lead">sg-mem 是一个独立运行的记忆后端：把记忆以 Markdown 落盘，提供检索、对话捕获与可选的 LLM 蒸馏/决策能力。DSH 插件、CLI、任何 MCP 客户端都能接入同一份记忆库。</p>
      <div class="actions">
        <a class="btn-main primary" href="/admin">进入管理台</a>
        <a class="btn-main" href="/health">查看健康状态</a>
      </div>
    </div>

    <div class="cards">
      <a class="card-link" href="/admin">
        <h3>管理台 /admin</h3>
        <p>首次打开先初始化管理员；登录后查看概览、检索记忆、与 Agent Bot 对话、管理用户与设置。</p>
      </a>
      <a class="card-link" href="/health">
        <h3>健康检查 /health</h3>
        <p>查看服务版本与运行状态（轻量公开；完整状态在管理台）。</p>
      </a>
      <a class="card-link" href="/mcp" onclick="event.preventDefault();alert('MCP 接口请使用 POST /mcp（Streamable HTTP）');">
        <h3>MCP-HTTP /mcp</h3>
        <p>官方 SDK FastMCP 的 Streamable HTTP 接口，需携带用户 API token。</p>
      </a>
    </div>

    <h2>接口</h2>
    <ul>
      <li><code>POST /api/v1/memory/*</code> — 记忆的写入/读取/编辑/检索/列表/删除（需用户 API token）</li>
      <li><code>POST /api/v1/memory/reflect</code> — 服务器端记忆召回（单轮：检索 + 综合回答）</li>
      <li><code>POST /api/v1/agent/chat</code> — 服务器端 agent（工具循环：自主检索/读取记忆后回答，返回 steps/citations）</li>
      <li><code>POST /api/v1/agent/chat/stream</code> — 同上，SSE 流式（reasoning/content/step/done）</li>
      <li><code>/api/v1/agent/sessions/*</code> — agent 会话列表/消息（按空间+用户隔离）</li>
      <li><code>POST /api/v1/decision/solve</code> — 服务器端决策（只返回结论，不落库）</li>
      <li><code>POST /api/v1/memory/soul</code> — 人物画像（性格/语气，不是记忆）；<code>/memory/soul/write</code> 提交，服务器 agent 合并</li>
      <li><code>POST /mcp</code> — MCP-HTTP（官方 SDK，8 个 client 工具）</li>
      <li><code>POST /api/v1/capture</code> — 对话捕获上报</li>
    </ul>

    <h2>快速接入</h2>
<pre><code>curl http://127.0.0.1:31799/health

# MCP-HTTP（列出工具；替换为用户 API token）
curl -X POST http://127.0.0.1:31799/mcp \
  -H 'Authorization: Bearer sgm_xxx' \
  -H 'content-type: application/json' \
  -H 'accept: application/json, text/event-stream' \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/list"}'</code></pre>

    <div class="footer">sg-mem-server · 管理台为独立构建的 Vue SPA（<a href="/admin">/admin</a>），本页由服务端直出。</div>
  </div>
</body>
</html>'''
