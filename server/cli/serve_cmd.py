"""服务生命周期命令：serve / restart / stop / status / version。"""

from __future__ import annotations

import os
import signal
import sys
from typing import Any, Optional

import typer

from server.core import process
from server.core.config import default_config_path
from server.repositories import db
from server.repositories import registry

from .app import VERSION, app
from .common import emit, fail, load_config, options


@app.command()
def serve(
    ctx: typer.Context,
    host: Optional[str] = typer.Option(None, "--host", help="监听地址"),
    port: Optional[int] = typer.Option(None, "--port", help="监听端口"),
    data_dir_opt: Optional[str] = typer.Option(None, "--data-dir", help="数据目录（覆盖全局）"),
    config_opt: Optional[str] = typer.Option(None, "--config", help="配置文件路径（覆盖全局）"),
    no_auto_restart: bool = typer.Option(False, "--no-auto-restart", help="关闭开发期代码变更自动重启"),
) -> None:
    """启动服务（前台运行，由 systemd/Docker 等进程管理器托管）。

    ``serve`` 单独接受 ``--data-dir``/``--config``，便于 systemd/Docker 直接传参。
    """
    state = options(ctx)
    if data_dir_opt:
        state = {**state, "data_dir": data_dir_opt}
    if config_opt:
        state = {**state, "config": config_opt}
    config = load_config(state)
    if host:
        config["host"] = host
    if port:
        config["port"] = port
    from server import memory_server

    if no_auto_restart:
        os.environ["SG_MEM_AUTO_RESTART"] = "0"
    server = memory_server.serve(config)
    if not no_auto_restart:
        memory_server.start_auto_restart()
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
    state = options(ctx)
    config = load_config(state)
    data_root = str(config["data_dir"])
    info = process.read_pid(data_root) or {}
    host = str(info.get("host") or config["host"])
    port = int(info.get("port") or config["port"])
    before = info.get("startedAt")
    try:
        pid = process.send(data_root, signal.SIGHUP, label="服务未运行")
    except process.NotRunning:
        fail(state, "服务未运行（没有 state/serve.pid）；用 sg-mem-server serve 启动", code=1)
    except PermissionError as error:
        fail(state, str(error))
    ready = process.wait_until(
        lambda: ((process.read_pid(data_root) or {}).get("startedAt") != before
                 and process.health(host, port) is not None),
        timeout=timeout)
    after = (process.read_pid(data_root) or {}).get("startedAt")
    if not ready:
        fail(state, f"已向 PID {pid} 发送 SIGHUP，但 {timeout}s 内 /health 未恢复；"
                     f"用 sg-mem-server status 查看")
    emit(state, {"pid": pid, "action": "restart", "startedAtBefore": before,
                  "startedAtAfter": after, "health": process.health(host, port)},
          text=f"已重启（PID {pid}，{timeout}s 内 /health 恢复正常）")


@app.command()
def stop(
    ctx: typer.Context,
    timeout: float = typer.Option(15.0, "--timeout", help="等待进程退出的秒数"),
) -> None:
    """请求服务优雅退出（SIGTERM → uvicorn should_exit）；是否再拉起由进程管理器决定。"""
    state = options(ctx)
    config = load_config(state)
    data_root = str(config["data_dir"])
    try:
        pid = process.send(data_root, signal.SIGTERM, label="服务未运行")
    except process.NotRunning:
        fail(state, "服务未运行（没有 state/serve.pid）", code=1)
    except PermissionError as error:
        fail(state, str(error))
    gone = process.wait_until(lambda: not process.is_alive(pid), timeout=timeout)
    if not gone:
        fail(state, f"已向 PID {pid} 发送 SIGTERM，但 {timeout}s 内进程未退出")
    emit(state, {"pid": pid, "action": "stop", "stopped": True},
          text=f"已停止（PID {pid}）；若由 systemd/Docker 托管且配置了自动拉起，会被再次启动")


@app.command()
def status(ctx: typer.Context) -> None:
    """查看运行状态：PID、/health、数据目录与基础统计（服务不在跑也能看）。"""
    state = options(ctx)
    config = load_config(state)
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
    emit(state, payload, headers=["项目", "值"], rows=rows)


@app.command()
def version(ctx: typer.Context) -> None:
    """显示版本信息。"""
    state = options(ctx)
    try:
        from server import app as app_module
        app_version = app_module.VERSION
    except Exception:  # noqa: BLE001 - 依赖缺失时仍能报版本
        app_version = VERSION
    payload = {
        "version": app_version,
        "cliVersion": VERSION,
        "schemaVersion": db.SCHEMA_VERSION,
        "python": sys.version.split()[0],
        "dataDir": str(load_config(state)["data_dir"]),
    }
    emit(state, payload, headers=["项目", "值"],
          rows=[["服务版本", app_version], ["CLI 版本", VERSION],
                ["数据库 schema", db.SCHEMA_VERSION], ["Python", payload["python"]]])
