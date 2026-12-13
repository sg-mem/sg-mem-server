#!/usr/bin/env python3
"""sg-mem-server：运维级统一 CLI（Typer）。

设计见 ``AiWork/CLI-统一命令规划.md``：

- **运维级**：在服务器本机执行，不需要登录 / API key / session；
- **离线优先**：直接读写 ``data_root``（SQLite + Markdown），服务不跑也能查数据；
- **不接管进程管理器**：``restart``/``stop`` 用操作系统标准信号（SIGHUP/SIGTERM）。

用法::

    sg-mem-server serve --host 127.0.0.1 --port 31799
    sg-mem-server restart
    sg-mem-server stats --json
    sg-mem-server memory search "部署" --limit 10
"""

from __future__ import annotations

import argparse
import getpass
import importlib.util
import json
import os
import signal
import sys
import unicodedata
from typing import Any, NoReturn, Optional

import typer

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import access  # noqa: E402
import capture  # noqa: E402
import db  # noqa: E402
import memory_store  # noqa: E402
import observability  # noqa: E402
import process  # noqa: E402
import providers  # noqa: E402
import registry  # noqa: E402
import search_store  # noqa: E402
import storage  # noqa: E402
from config import default_config_path, resolve_config  # noqa: E402

VERSION = "0.6.0"

app = typer.Typer(
    name="sg-mem-server",
    help="sg-mem 记忆服务运维命令（运维级，免鉴权；直接读写 data_root）。",
    no_args_is_help=True,
    add_completion=True,
    context_settings={"help_option_names": ["-h", "--help"]},
)

_DEFAULTS = {"data_dir": None, "config": None, "space": None, "json": False, "yes": False}


# ---------------------------------------------------------------------------
# 全局状态与配置
# ---------------------------------------------------------------------------


@app.callback()
def _root_callback(
    ctx: typer.Context,
    data_dir: Optional[str] = typer.Option(None, "--data-dir", help="数据目录（data_root）"),
    config_path: Optional[str] = typer.Option(None, "--config", help="JSON 配置文件路径"),
    space: Optional[str] = typer.Option(None, "--space", help="空间 id 或名称"),
    json_mode: bool = typer.Option(False, "--json", help="stdout 只输出 JSON"),
    yes: bool = typer.Option(False, "--yes", help="跳过确认"),
) -> None:
    """全局选项必须写在子命令之前，例如：``sg-mem-server --json stats``。"""
    ctx.obj = {"data_dir": data_dir, "config": config_path, "space": space,
               "json": json_mode, "yes": yes}


def _state(ctx: typer.Context) -> dict[str, Any]:
    if not isinstance(ctx.obj, dict):
        ctx.obj = dict(_DEFAULTS)
    return ctx.obj


def _json_enabled(state: dict[str, Any]) -> bool:
    return bool(state.get("json")) or os.environ.get("SG_MEM_CLI_JSON", "").strip() in {"1", "true", "yes"}


def _config(state: dict[str, Any]) -> dict[str, Any]:
    args = argparse.Namespace(data_dir=state.get("data_dir"), host=None, port=None,
                              config=state.get("config"))
    return resolve_config(args)


def _data_root(state: dict[str, Any]) -> str:
    return str(_config(state)["data_dir"])


# ---------------------------------------------------------------------------
# 输出：JSON 信封 / 表格 / 错误
# ---------------------------------------------------------------------------


def _dump(payload: Any) -> str:
    return json.dumps(payload, ensure_ascii=False, indent=2, default=str)


def _emit(state: dict[str, Any], payload: Any, *, text: Optional[str] = None,
          headers: Optional[list[str]] = None,
          rows: Optional[list[list[Any]]] = None) -> None:
    if _json_enabled(state):
        typer.echo(_dump({"ok": True, "data": payload}))
        return
    if headers is not None:
        typer.echo(_table(headers, rows or []))
        return
    if text is not None:
        typer.echo(text)
        return
    typer.echo(_dump(payload))


def _fail(state: dict[str, Any], message: str, *, code: int = 1,
          error: str = "cli_error") -> NoReturn:
    if _json_enabled(state):
        typer.echo(_dump({"ok": False, "error": error, "message": message}))
    typer.echo(f"错误：{message}", err=True)
    raise typer.Exit(code)


def _width(value: Any) -> int:
    text = "-" if value is None else str(value)
    return sum(2 if unicodedata.east_asian_width(ch) in "WF" else 1 for ch in text)


def _cell(value: Any, width: int) -> str:
    text = "-" if value is None else str(value)
    return text + " " * max(0, width - _width(text))


def _table(headers: list[str], rows: list[list[Any]]) -> str:
    widths = [_width(header) for header in headers]
    for row in rows:
        for index in range(len(headers)):
            width = _width(row[index] if index < len(row) else None)
            if width > widths[index]:
                widths[index] = width
    lines = ["  ".join(_cell(header, widths[i]) for i, header in enumerate(headers)).rstrip()]
    lines.append("  ".join("-" * width for width in widths))
    for row in rows:
        cells = [_cell(row[i] if i < len(row) else None, widths[i]) for i in range(len(headers))]
        lines.append("  ".join(cells).rstrip())
    return "\n".join(lines)


_SENSITIVE = {"apikey", "apikeyenv", "password", "token", "secret", "clientsecret"}


def _is_sensitive(key: Any) -> bool:
    name = str(key).lower()
    return name in _SENSITIVE or name.endswith("apikey") or name.endswith("secret")


def _redact(value: Any) -> Any:
    if isinstance(value, dict):
        return {key: ("<redacted>" if _is_sensitive(key) else _redact(item))
                for key, item in value.items()}
    if isinstance(value, list):
        return [_redact(item) for item in value]
    return value


# ---------------------------------------------------------------------------
# 空间与身份（直连模式：无鉴权，按"运维"身份拿全部可见库）
# ---------------------------------------------------------------------------


def _all_spaces(data_root: str) -> list[dict[str, Any]]:
    return registry.list_spaces(data_root, view="all")


def _resolve_space(state: dict[str, Any], data_root: str, ref: Optional[str]) -> dict[str, Any]:
    ref = ref or state.get("space")
    spaces = _all_spaces(data_root)
    if ref:
        for space in spaces:
            if space["id"] == ref or space["name"] == ref:
                return space
        _fail(state, f"空间不存在：{ref}")
    if len(spaces) == 1:
        return spaces[0]
    if not spaces:
        _fail(state, "还没有任何空间，请先执行 sg-mem-server init")
    listing = ", ".join(f"{space['id']}({space['name']})" for space in spaces[:10])
    _fail(state, f"存在多个空间，请用 --space 指定：{listing}")


def _identity(data_root: str, space: dict[str, Any], *,
              actor: Optional[str] = None) -> tuple[access.SpaceIdentity, str]:
    others = registry.all_spaces(data_root)
    space_dir = storage.resolve_space_dir(space, data_root, others)
    members = registry.list_members(data_root, space["id"])
    user = registry.get_user(data_root, str(space["ownerUserId"]))
    if actor:
        user = registry.get_user_by_name(data_root, actor) or registry.get_user(data_root, actor)
    if user is None:
        raise registry.not_found(f"用户不存在：{actor}")
    identity = access.build_identity(
        user_id=user["id"], user_name=user["name"], space=space, space_dir=space_dir,
        role="owner", memory_access="all", permission="write", is_system_admin=True,
        kind="cli", member_ids=[member["userId"] for member in members])
    return identity, space_dir


def _space_context(state: dict[str, Any], data_root: str) -> dict[str, Any]:
    space = _resolve_space(state, data_root, None)
    identity, space_dir = _identity(data_root, space)
    return {"space": space, "identity": identity, "space_dir": space_dir}


def _ask_password() -> str:
    first = getpass.getpass("密码（至少 6 位）：")
    second = getpass.getpass("再输一次：")
    if first != second:
        typer.echo("两次输入的密码不一致", err=True)
        raise typer.Exit(1)
    if len(first) < 6:
        typer.echo("密码至少 6 位", err=True)
        raise typer.Exit(1)
    return first


# ---------------------------------------------------------------------------
# 生命周期
# ---------------------------------------------------------------------------


@app.command()
def serve(
    ctx: typer.Context,
    host: Optional[str] = typer.Option(None, "--host", help="监听地址"),
    port: Optional[int] = typer.Option(None, "--port", help="监听端口"),
    no_auto_restart: bool = typer.Option(False, "--no-auto-restart", help="关闭开发期代码变更自动重启"),
) -> None:
    """启动服务（前台运行，由 systemd/Docker 等进程管理器托管）。"""
    state = _state(ctx)
    config = _config(state)
    if host:
        config["host"] = host
    if port:
        config["port"] = port
    import memory_server

    if no_auto_restart:
        os.environ["SG_MEM_AUTO_RESTART"] = "0"
    server = memory_server.serve(config)
    if not no_auto_restart:
        memory_server.start_auto_restart(HERE)
    typer.echo(f"sg-mem-server 监听 http://{config['host']}:{config['port']} "
               f"(data={config['data_dir']}, pid={os.getpid()})")
    try:
        server.run()
    finally:
        process.clear_pid(config["data_dir"], only_pid=os.getpid())


@app.command()
def restart(
    ctx: typer.Context,
    timeout: float = typer.Option(15.0, "--timeout", help="等待 /health 恢复的秒数"),
) -> None:
    """请求运行中的服务原地重启（SIGHUP → 进程内 os.execv，PID 不变）。"""
    state = _state(ctx)
    config = _config(state)
    data_root = str(config["data_dir"])
    info = process.read_pid(data_root) or {}
    host = str(info.get("host") or config["host"])
    port = int(info.get("port") or config["port"])
    before = info.get("startedAt")
    try:
        pid = process.send(data_root, signal.SIGHUP, label="服务未运行")
    except process.NotRunning:
        _fail(state, "服务未运行（没有 state/serve.pid）；用 sg-mem-server serve 启动", code=1)
    except PermissionError as error:
        _fail(state, str(error))
    ready = process.wait_until(
        lambda: ((process.read_pid(data_root) or {}).get("startedAt") != before
                 and process.health(host, port) is not None),
        timeout=timeout)
    after = (process.read_pid(data_root) or {}).get("startedAt")
    if not ready:
        _fail(state, f"已向 PID {pid} 发送 SIGHUP，但 {timeout}s 内 /health 未恢复；"
                     f"用 sg-mem-server status 查看")
    _emit(state, {"pid": pid, "action": "restart", "startedAtBefore": before,
                  "startedAtAfter": after, "health": process.health(host, port)},
          text=f"已重启（PID {pid}，{timeout}s 内 /health 恢复正常）")


@app.command()
def stop(
    ctx: typer.Context,
    timeout: float = typer.Option(15.0, "--timeout", help="等待进程退出的秒数"),
) -> None:
    """请求服务优雅退出（SIGTERM → uvicorn should_exit）；是否再拉起由进程管理器决定。"""
    state = _state(ctx)
    config = _config(state)
    data_root = str(config["data_dir"])
    try:
        pid = process.send(data_root, signal.SIGTERM, label="服务未运行")
    except process.NotRunning:
        _fail(state, "服务未运行（没有 state/serve.pid）", code=1)
    except PermissionError as error:
        _fail(state, str(error))
    gone = process.wait_until(lambda: not process.is_alive(pid), timeout=timeout)
    if not gone:
        _fail(state, f"已向 PID {pid} 发送 SIGTERM，但 {timeout}s 内进程未退出")
    _emit(state, {"pid": pid, "action": "stop", "stopped": True},
          text=f"已停止（PID {pid}）；若由 systemd/Docker 托管且配置了自动拉起，会被再次启动")


@app.command()
def status(ctx: typer.Context) -> None:
    """查看运行状态：PID、/health、数据目录与基础统计（服务不在跑也能看）。"""
    state = _state(ctx)
    config = _config(state)
    data_root = str(config["data_dir"])
    info = process.status(data_root)
    pid_info = process.read_pid(data_root) or {}
    host = str(pid_info.get("host") or config["host"])
    port = int(pid_info.get("port") or config["port"])
    health = process.health(host, port) if info["running"] else None
    counts: dict[str, Any] = {}
    db_path = db.db_path(data_root)
    db_bytes = os.path.getsize(db_path) if os.path.isfile(db_path) else 0
    if os.path.isdir(data_root):
        try:
            db.init_db(data_root)
            counts = registry.stats(data_root)
        except Exception as error:  # noqa: BLE001 - 未初始化时只报提示
            counts = {"error": str(error)}
    payload = {
        "running": info["running"],
        "pid": info["pid"],
        "stalePidFile": info["stale"],
        "startedAt": info.get("startedAt"),
        "health": health,
        "dataDir": data_root,
        "configPath": default_config_path(),
        "databaseBytes": db_bytes,
        "counts": counts,
    }
    rows = [
        ["运行状态", "运行中" if info["running"] else ("PID 文件已过期" if info["stale"] else "未运行")],
        ["PID", info["pid"]],
        ["启动时间", info.get("startedAt")],
        ["/health", health.get("version") if isinstance(health, dict) else "不可达"],
        ["数据目录", data_root],
        ["数据库大小", f"{db_bytes / 1024:.1f} KB"],
        ["用户/空间/key", f"{counts.get('users', '-')}/{counts.get('spaces', '-')}/{counts.get('keys', '-')}"],
    ]
    _emit(state, payload, headers=["项目", "值"], rows=rows)


@app.command()
def version(ctx: typer.Context) -> None:
    """显示版本信息。"""
    state = _state(ctx)
    try:
        import app as app_module
        app_version = app_module.VERSION
    except Exception:  # noqa: BLE001 - 依赖缺失时仍能报版本
        app_version = VERSION
    payload = {
        "version": app_version,
        "cliVersion": VERSION,
        "schemaVersion": db.SCHEMA_VERSION,
        "python": sys.version.split()[0],
        "dataDir": str(_config(state)["data_dir"]),
    }
    _emit(state, payload, headers=["项目", "值"],
          rows=[["服务版本", app_version], ["CLI 版本", VERSION],
                ["数据库 schema", db.SCHEMA_VERSION], ["Python", payload["python"]]])


@app.command()
def stats(ctx: typer.Context) -> None:
    """服务整体计数与数据目录占用。"""
    state = _state(ctx)
    data_root = _data_root(state)
    if not os.path.isdir(data_root):
        _fail(state, f"数据目录不存在：{data_root}")
    db.init_db(data_root)
    counts = registry.stats(data_root)
    disk = storage.directory_stats(data_root)
    payload = {"dataDir": data_root, "counts": counts, "disk": disk}
    rows = [["用户", counts["users"]], ["空间", counts["spaces"]],
            ["回收站空间", counts["trashedSpaces"]], ["有效 key", counts["keys"]],
            ["成员关系", counts["members"]], ["文件数", disk["files"]],
            ["占用", f"{disk['bytes'] / 1024 / 1024:.2f} MB"]]
    _emit(state, payload, headers=["项目", "值"], rows=rows)


@app.command("migrate-legacy")
def migrate_legacy(
    ctx: typer.Context,
    apply_: bool = typer.Option(False, "--apply", help="真正执行迁移（默认只做 dry-run）"),
    dry_run: bool = typer.Option(False, "--dry-run", help="只报告，不改动（默认行为）"),
) -> None:
    """迁移旧 users.json / users/<id>/ 到记忆空间模型（先停服务）。"""
    state = _state(ctx)
    data_root = _data_root(state)
    module = _load_migrate_legacy()
    argv = ["--data-dir", data_root]
    if apply_ and not dry_run:
        argv.append("--apply")
    code = module.main(argv)
    raise typer.Exit(code)


def _load_migrate_legacy() -> Any:
    path = os.path.join(HERE, "tools", "migrate_legacy.py")
    spec = importlib.util.spec_from_file_location("sg_mem_migrate_legacy", path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"无法加载迁移脚本：{path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# ---------------------------------------------------------------------------
# 初始化
# ---------------------------------------------------------------------------


@app.command()
def init(
    ctx: typer.Context,
    name: str = typer.Option("admin", "--name", help="管理员用户名"),
    password: Optional[str] = typer.Option(None, "--password", help="非交互密码（缺省交互输入）"),
    no_space: bool = typer.Option(False, "--no-space", help="不创建初始空间"),
) -> None:
    """空库初始化首个管理员（服务未运行时也可执行）。"""
    state = _state(ctx)
    data_root = _data_root(state)
    legacy = os.path.join(data_root, "users.json")
    if os.path.isfile(legacy):
        _fail(state, f"检测到旧注册表 {legacy}；请先 sg-mem-server migrate-legacy --apply")
    db.init_db(data_root)
    existing = registry.list_users(data_root)
    if existing:
        _fail(state, f"已有 {len(existing)} 个用户，不能重复初始化；新增用户请用 user create")
    secret = password or _ask_password()
    try:
        result = registry.create_user(data_root, name, "admin", secret, with_space=not no_space)
    except Exception as error:  # noqa: BLE001
        _fail(state, str(error))
    payload = {"user": result["user"], "space": result.get("space")}
    _emit(state, payload, text=f"管理员 {name} 已创建（数据目录：{data_root}）")


# ---------------------------------------------------------------------------
# config
# ---------------------------------------------------------------------------


config_app = typer.Typer(help="配置查看（只读）", no_args_is_help=True)
app.add_typer(config_app, name="config")


@config_app.command("path")
def config_path_cmd(ctx: typer.Context) -> None:
    """显示默认配置文件路径。"""
    state = _state(ctx)
    _emit(state, {"configPath": default_config_path()}, text=default_config_path())


@config_app.command("show")
def config_show(ctx: typer.Context) -> None:
    """显示生效配置及其来源（敏感字段脱敏）。"""
    state = _state(ctx)
    config = _config(state)
    payload = {
        "configPath": config.get("config_path"),
        "dataDir": config.get("data_dir"),
        "host": config.get("host"),
        "port": config.get("port"),
        "providers": _redact(config.get("providers") or {}),
        "providerDefaults": config.get("providerDefaults") or {},
        "defaults": config.get("defaults") or {},
    }
    rows = [["配置路径", payload["configPath"]], ["数据目录", payload["dataDir"]],
            ["host", payload["host"]], ["port", payload["port"]]]
    providers_cfg = payload["providers"]
    emb = providers_cfg.get("embedding") or []
    llm = providers_cfg.get("llm") or []
    rows.append(["embedding 服务商", f"{len(emb)} 个"])
    rows.append(["llm 服务商", f"{len(llm)} 个"])
    _emit(state, payload, headers=["项目", "值"], rows=rows)


# ---------------------------------------------------------------------------
# user
# ---------------------------------------------------------------------------


user_app = typer.Typer(help="用户查看与改密", no_args_is_help=True)
app.add_typer(user_app, name="user")


def _find_user(state: dict[str, Any], data_root: str, ref: str) -> dict[str, Any]:
    user = registry.get_user_by_name(data_root, ref) or registry.get_user(data_root, ref)
    if user is None:
        _fail(state, f"用户不存在：{ref}")
    return user


@user_app.command("list")
def user_list(ctx: typer.Context) -> None:
    """列出全部用户。"""
    state = _state(ctx)
    data_root = _data_root(state)
    db.init_db(data_root)
    users = registry.list_users(data_root)
    payload = users
    rows = [[user["id"], user["name"], user["role"], user["status"],
             user.get("spaceCount"), user.get("keyCount"), user.get("lastLoginAt")]
            for user in users]
    _emit(state, payload, headers=["id", "名称", "角色", "状态", "空间数", "key 数", "最近登录"],
          rows=rows)


@user_app.command("get")
def user_get(ctx: typer.Context, ref: str = typer.Argument(..., help="用户名或 id")) -> None:
    """查看单个用户及其所属空间。"""
    state = _state(ctx)
    data_root = _data_root(state)
    user = _find_user(state, data_root, ref)
    spaces = registry.list_spaces(data_root, view="mine", user_id=user["id"])
    payload = {"user": user, "spaces": spaces}
    rows = [[space["id"], space["name"], space["status"]] for space in spaces]
    text = _table(["id", "名称", "角色", "状态"],
                  [[user["id"], user["name"], user["role"], user["status"]]])
    text += "\n\n所属空间：\n" + _table(["空间 id", "名称", "状态"], rows)
    _emit(state, payload, text=text)


@user_app.command("password")
def user_password(
    ctx: typer.Context,
    ref: str = typer.Argument(..., help="用户名或 id"),
    password: Optional[str] = typer.Option(None, "--password", help="非交互密码（缺省交互输入）"),
) -> None:
    """重置/设置用户密码（服务停止时也可用）。"""
    state = _state(ctx)
    data_root = _data_root(state)
    user = _find_user(state, data_root, ref)
    secret = password or _ask_password()
    try:
        registry.change_password(data_root, user["id"], secret, actor_user_id=None)
    except Exception as error:  # noqa: BLE001
        _fail(state, str(error))
    _emit(state, {"id": user["id"], "name": user["name"]}, text=f"用户 {user['name']} 的密码已更新")


# ---------------------------------------------------------------------------
# key
# ---------------------------------------------------------------------------


key_app = typer.Typer(help="API key 查看", no_args_is_help=True)
app.add_typer(key_app, name="key")


@key_app.command("list")
def key_list(ctx: typer.Context) -> None:
    """列出 API key（不输出明文 token）。"""
    state = _state(ctx)
    data_root = _data_root(state)
    db.init_db(data_root)
    space = None
    if state.get("space") or len(_all_spaces(data_root)) == 1:
        space = _resolve_space(state, data_root, None)
    keys = registry.list_keys(data_root, space_id=space["id"] if space else None)
    rows = [[key["id"], key["name"], key.get("ownerName"), key["hint"], key["status"],
             key["createdAt"], key["lastUsedAt"],
             ",".join(grant["spaceId"] for grant in key.get("grants") or [])]
            for key in keys]
    _emit(state, keys, headers=["id", "名称", "所属用户", "提示", "状态", "创建时间",
                                "最近使用", "授权空间"], rows=rows)


# ---------------------------------------------------------------------------
# space
# ---------------------------------------------------------------------------


space_app = typer.Typer(help="空间查看", no_args_is_help=True)
app.add_typer(space_app, name="space")


@space_app.command("list")
def space_list(ctx: typer.Context) -> None:
    """列出全部空间（含回收站状态）。"""
    state = _state(ctx)
    data_root = _data_root(state)
    db.init_db(data_root)
    spaces = _all_spaces(data_root)
    rows = [[space["id"], space["name"], space.get("ownerName"), space["status"],
             space["storageMode"], space.get("updatedAt")] for space in spaces]
    _emit(state, spaces, headers=["id", "名称", "owner", "状态", "存储模式", "更新时间"],
          rows=rows)


@space_app.command("get")
def space_get(ctx: typer.Context) -> None:
    """查看当前（或 --space 指定）空间详情。"""
    state = _state(ctx)
    data_root = _data_root(state)
    space = _resolve_space(state, data_root, None)
    members = registry.list_members(data_root, space["id"])
    context = _space_context(state, data_root)
    disk = storage.directory_stats(context["space_dir"])
    payload = {"space": space, "spaceDir": context["space_dir"],
               "memberCount": len(members), "disk": disk}
    rows = [["id", space["id"]], ["名称", space["name"]], ["owner", space.get("ownerName")],
            ["状态", space["status"]], ["存储模式", space["storageMode"]],
            ["存储路径", space["storagePath"]], ["成员数", len(members)],
            ["占用", f"{disk['bytes'] / 1024 / 1024:.2f} MB（{disk['files']} 文件）"]]
    _emit(state, payload, headers=["项目", "值"], rows=rows)


@space_app.command("stats")
def space_stats(ctx: typer.Context) -> None:
    """当前空间条目统计。"""
    state = _state(ctx)
    data_root = _data_root(state)
    context = _space_context(state, data_root)
    stat = memory_store.space_stats(context["space_dir"],
                                    access.libraries(context["space_dir"], context["identity"]))
    disk = storage.directory_stats(context["space_dir"])
    counts = capture.count_captures(context["space_dir"])
    payload = {"spaceId": context["space"]["id"], "stats": stat, "disk": disk, "captures": counts}
    rows = [["条目数", stat["entries"]], ["字节", stat["bytes"]], ["最后更新", stat["lastUpdated"]],
            ["文件数", disk["files"]], ["占用", f"{disk['bytes'] / 1024 / 1024:.2f} MB"],
            ["捕获行数", counts.get("lines")]]
    rows += [[f"类型 {key}", value] for key, value in sorted(stat["perType"].items())]
    _emit(state, payload, headers=["项目", "值"], rows=rows)


member_app = typer.Typer(help="空间成员", no_args_is_help=True)
space_app.add_typer(member_app, name="member")


@member_app.command("list")
def space_member_list(ctx: typer.Context) -> None:
    """列出当前空间成员。"""
    state = _state(ctx)
    data_root = _data_root(state)
    space = _resolve_space(state, data_root, None)
    members = registry.list_members(data_root, space["id"])
    rows = [[member["userId"], member.get("name"), member["role"], member["memoryAccess"],
             member["joinedAt"], "是" if member.get("disabled") else ""] for member in members]
    _emit(state, members, headers=["userId", "名称", "角色", "记忆可见", "加入时间", "禁用"],
          rows=rows)


# ---------------------------------------------------------------------------
# memory（读取）
# ---------------------------------------------------------------------------


memory_app = typer.Typer(help="记忆数据查询", no_args_is_help=True)
app.add_typer(memory_app, name="memory")


@memory_app.command("search")
def memory_search(
    ctx: typer.Context,
    query: str = typer.Argument(..., help="检索词"),
    type_: Optional[str] = typer.Option(None, "--type", help="按类型过滤"),
    tag: list[str] = typer.Option([], "--tag", help="按标签过滤（可重复）"),
    limit: int = typer.Option(8, "--limit", help="返回条数上限（最大 50）"),
) -> None:
    """关键词 + 可选向量融合检索。"""
    state = _state(ctx)
    data_root = _data_root(state)
    context = _space_context(state, data_root)
    config = _config(state)
    embedding = providers.config_for_space(context["space"], config).get("embedding") or {}
    libraries = access.libraries(context["space_dir"], context["identity"])
    vectors = os.path.join(data_root, "state", "vectors", f"{context['space']['id']}.json")
    payload = {"query": query}
    if type_:
        payload["type"] = type_
    if tag:
        payload["tags"] = list(tag)
    payload["limit"] = max(1, min(50, int(limit)))
    result = search_store.search(context["space_dir"], payload, embedding,
                                 libraries=libraries, vectors_path=vectors)
    if not result.get("ok"):
        _fail(state, str(result.get("message") or "检索失败"))
    rows = [[item["score"], item["type"], item["title"], item["uri"], item.get("snippet", "")[:60]]
            for item in result.get("results", [])]
    header = f"检索 \"{query}\"（mode={result.get('mode')}，命中 {len(rows)} 条）"
    _emit(state, result, text=header + "\n" + _table(
        ["score", "类型", "标题", "uri", "摘要"], rows))


@memory_app.command("list")
def memory_list(
    ctx: typer.Context,
    type_: Optional[str] = typer.Option(None, "--type", help="按类型过滤"),
    layer: Optional[str] = typer.Option(None, "--layer", help="self / space"),
    limit: int = typer.Option(20, "--limit", help="返回条数上限（最大 100）"),
    offset: int = typer.Option(0, "--offset", help="偏移"),
) -> None:
    """列出条目（不含正文）。"""
    state = _state(ctx)
    data_root = _data_root(state)
    context = _space_context(state, data_root)
    libraries = access.libraries(context["space_dir"], context["identity"])
    body: dict[str, Any] = {"limit": limit, "offset": offset}
    if type_:
        body["type"] = type_
    if layer:
        body["layer"] = layer
    result = memory_store.list_entries(context["space_dir"], body, libraries)
    rows = [[entry["uri"], entry["type"], entry["title"], entry["layer"],
             entry["author"], entry["updated"]] for entry in result["entries"]]
    text = (f"共 {result['total']} 条，显示 {result['offset']}~"
            f"{result['offset'] + len(rows) - 1 if rows else 0}\n"
            + _table(["uri", "类型", "标题", "层", "作者", "更新时间"], rows))
    _emit(state, result, text=text)


@memory_app.command("read")
def memory_read(ctx: typer.Context, uri: str = typer.Argument(..., help="记忆 uri")) -> None:
    """读取单条记忆正文。"""
    state = _state(ctx)
    data_root = _data_root(state)
    context = _space_context(state, data_root)
    entry = memory_store.read_entry(context["space_dir"], uri)
    if entry is None:
        _fail(state, f"条目不存在：{uri}")
    meta = [["uri", entry["uri"]], ["type", entry["type"]], ["title", entry["title"]],
            ["tags", ", ".join(entry["tags"])], ["layer", entry["layer"]],
            ["author", entry["author"]], ["created", entry["created"]],
            ["updated", entry["updated"]]]
    text = _table(["项目", "值"], meta) + "\n\n" + str(entry.get("body") or "")
    _emit(state, entry, text=text)


@memory_app.command("tree")
def memory_tree(ctx: typer.Context) -> None:
    """空间目录树（可见 Markdown 文件）。"""
    state = _state(ctx)
    data_root = _data_root(state)
    context = _space_context(state, data_root)
    libraries = access.libraries(context["space_dir"], context["identity"])
    nodes = memory_store.walk_tree(context["space_dir"], libraries)
    rows = [[node.get("uri"), node.get("layer"), node.get("size"), node.get("updatedAt")]
            for node in nodes]
    _emit(state, nodes, headers=["uri", "层", "字节", "更新时间"], rows=rows)


@memory_app.command("overview")
def memory_overview(ctx: typer.Context,
                    layer: str = typer.Option("self", "--layer", help="self / space")) -> None:
    """MEMORY.md 风格的文本总览。"""
    state = _state(ctx)
    data_root = _data_root(state)
    context = _space_context(state, data_root)
    libraries = access.libraries(context["space_dir"], context["identity"])
    entries = memory_store.scan_entries(context["space_dir"], libraries)
    if layer == "space":
        entries = [entry for entry in entries if entry["layer"] == memory_store.LAYER_SPACE]
    text = memory_store.overview_text(entries)
    _emit(state, {"content": text, "count": len(entries)}, text=text)


# ---------------------------------------------------------------------------
# 观测 / 捕获 / 审计
# ---------------------------------------------------------------------------


observability_app = typer.Typer(help="LLM/嵌入调用观测（离线读库）", no_args_is_help=True)
app.add_typer(observability_app, name="observability")


@observability_app.command("summary")
def observability_summary(
    ctx: typer.Context,
    hours: int = typer.Option(24, "--hours", help="统计窗口（小时）"),
) -> None:
    """最近 N 小时的 LLM / 嵌入调用汇总。"""
    state = _state(ctx)
    data_root = _data_root(state)
    db.init_db(data_root)
    payload = observability.summary(data_root, hours=hours)
    rows = [["窗口", f"{payload['windowHours']} 小时"],
            ["LLM 调用", payload["llm"].get("total")],
            ["LLM 失败", payload["llm"].get("errors")],
            ["嵌入调用", payload["embed"].get("total")],
            ["嵌入失败", payload["embed"].get("errors")],
            ["在途", payload.get("inflight")]]
    _emit(state, payload, headers=["项目", "值"], rows=rows)


@observability_app.command("llm")
def observability_llm(
    ctx: typer.Context,
    limit: int = typer.Option(20, "--limit", help="条数上限"),
) -> None:
    """最近的 LLM 调用记录。"""
    state = _state(ctx)
    data_root = _data_root(state)
    db.init_db(data_root)
    rows = observability.list_llm_calls(data_root, limit=limit)
    table_rows = [[row.get("ts"), row.get("model"), row.get("status"),
                   row.get("durationMs"), row.get("httpStatus"), row.get("error")] for row in rows]
    _emit(state, rows, headers=["时间", "模型", "状态", "耗时ms", "HTTP", "错误"], rows=table_rows)


@observability_app.command("embed")
def observability_embed(
    ctx: typer.Context,
    limit: int = typer.Option(20, "--limit", help="条数上限"),
) -> None:
    """最近的嵌入调用记录。"""
    state = _state(ctx)
    data_root = _data_root(state)
    db.init_db(data_root)
    rows = observability.list_embed_calls(data_root, limit=limit)
    table_rows = [[row.get("ts"), row.get("kind"), row.get("model"), row.get("status"),
                   row.get("durationMs"), row.get("inputs"), row.get("error")] for row in rows]
    _emit(state, rows, headers=["时间", "类型", "模型", "状态", "耗时ms", "输入数", "错误"],
          rows=table_rows)


capture_app = typer.Typer(help="会话捕获统计", no_args_is_help=True)
app.add_typer(capture_app, name="capture")


@capture_app.command("stats")
def capture_stats(ctx: typer.Context) -> None:
    """当前空间捕获行数与文件数。"""
    state = _state(ctx)
    data_root = _data_root(state)
    context = _space_context(state, data_root)
    counts = capture.count_captures(context["space_dir"])
    _emit(state, {"spaceId": context["space"]["id"], **counts},
          text=f"捕获行数：{counts.get('lines', 0)}\n文件数：{counts.get('files', 0)}")


audit_app = typer.Typer(help="审计事件", no_args_is_help=True)
app.add_typer(audit_app, name="audit")


@audit_app.command("list")
def audit_list(
    ctx: typer.Context,
    limit: int = typer.Option(50, "--limit", help="条数上限"),
    space: Optional[str] = typer.Option(None, "--space-id", help="只看某个空间"),
) -> None:
    """最近的审计事件。"""
    state = _state(ctx)
    data_root = _data_root(state)
    db.init_db(data_root)
    events = registry.list_audit(data_root, limit=limit, space_id=space)
    rows = [[event.get("ts"), event.get("actorKind") or event.get("actor_kind"),
             event.get("action"), event.get("target"), event.get("spaceId")] for event in events]
    _emit(state, events, headers=["时间", "主体", "动作", "对象", "空间"], rows=rows)


# ---------------------------------------------------------------------------
# 入口
# ---------------------------------------------------------------------------


def main(argv: Optional[list[str]] = None) -> int:
    try:
        app(args=argv, prog_name="sg-mem-server")
    except SystemExit as exit_error:
        return int(exit_error.code or 0)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
