"""记忆服务入口：FastAPI + Uvicorn（单 worker）。

启动示例::

    python3 server/memory_server.py --data-dir /home/dongasai/sg-mem --port 31799

client API：``/health``、``/api/v1/*``、``/mcp``（Bearer client-token）
admin API：``/admin``、``/admin/api/*``（管理员账号密码登录 session）
"""

from __future__ import annotations

import argparse
import getpass
import os
import signal
import sys
import threading
import time
from typing import Any, Callable

import uvicorn

if __package__ in (None, ""):
    # 以脚本方式运行（``python3 server/memory_server.py ...``，部分旧部署单元仍这么写）时：
    # 直接用脚本方式跑会把 server/ 放进 sys.path，遮蔽官方 mcp SDK，而且解释器可能缺依赖。
    # 这里自举到仓库内 .venv，并以 ``python -m server serve`` 重新执行；参数原样透传。
    _here = os.path.dirname(os.path.abspath(__file__))
    _root = os.path.dirname(_here)
    _venv_python = os.path.join(_root, ".venv", "bin", "python")
    if os.path.isfile(_venv_python) and os.path.abspath(sys.executable) != os.path.abspath(_venv_python):
        _env = dict(os.environ)
        _env["PYTHONPATH"] = _root if not _env.get("PYTHONPATH") else _root + os.pathsep + _env["PYTHONPATH"]
        os.execve(_venv_python, [_venv_python, "-m", "server", "serve", *sys.argv[1:]], _env)
    raise SystemExit("请从仓库根目录运行：python3 -m server serve --data-dir <data_root>")

from server import __version__
from server.app import create_app
from server.core import paths, process
from server.core.config import resolve_config
from server.repositories import registry
from server.repositories import storage


VERSION = __version__


def exec_self() -> None:
    """原地重新执行自身（``python -m server`` + 原参数，PID 不变）。

    用 ``-m server`` 而不是 ``sys.argv[0]``：无论当前是从 ``sg-mem-server``、
    ``python -m server`` 还是 ``python -m server.cli`` 启动，都能重新进入包。
    """
    env = dict(os.environ)
    root = str(paths.REPO_ROOT)
    env["PYTHONPATH"] = root if not env.get("PYTHONPATH") else root + os.pathsep + env["PYTHONPATH"]
    os.execve(sys.executable, [sys.executable, "-m", "server", *sys.argv[1:]], env)


def restart_self() -> None:
    """异步重启当前进程（不阻塞请求线程）。"""
    def _do() -> None:
        time.sleep(0.3)
        sys.stderr.write("[memory] 收到重启请求，正在重启...\n")
        sys.stderr.flush()
        exec_self()
    threading.Thread(target=_do, daemon=True).start()


def install_restart_signal() -> None:
    """SIGHUP = 重新执行当前进程（与 gunicorn/nginx 的重载约定一致，PID 不变）。

    CLI 的 ``restart`` 只负责投递这个信号；不依赖 systemd。
    """
    if not hasattr(signal, "SIGHUP"):
        return

    def _handler(_signum: int, _frame: Any) -> None:
        restart_self()

    try:
        signal.signal(signal.SIGHUP, _handler)
    except (ValueError, OSError):  # 非主线程/受限环境
        pass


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


def start_auto_restart(watch_dir: str | None = None, interval: float = 2.0) -> None:
    """开发期代码变更自动重启（SG_MEM_AUTO_RESTART=0 关闭）。"""
    if os.environ.get("SG_MEM_AUTO_RESTART", "1").strip().lower() in {"0", "false", "no", "off"}:
        return
    watch_dir = watch_dir or str(paths.SERVER_DIR)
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
            exec_self()

    threading.Thread(target=_loop, daemon=True, name="sg-mem-auto-restart").start()


def serve(config: dict[str, Any], on_ready: Callable[[Any], None] | None = None) -> uvicorn.Server:
    """建库并创建 Uvicorn server（供 main 与测试复用）。"""
    app = create_app(config, restart=restart_self)
    uvicorn_config = uvicorn.Config(app, host=config["host"], port=config["port"],
                                    log_level="warning", access_log=False)
    server = uvicorn.Server(uvicorn_config)
    process.write_pid(config["data_dir"], host=config["host"], port=config["port"])
    install_restart_signal()
    if on_ready is not None:
        on_ready(server)
    return server


def reset_admin_password(config: dict[str, Any], name: str, password: str) -> int:
    """命令行重置管理员密码（忘记后台密码时的兜底入口，不启动服务）。"""
    name = str(name or "admin").strip() or "admin"
    data_root = config["data_dir"]
    legacy = os.path.join(data_root, "users.json")
    if os.path.isfile(legacy):
        print(f"检测到旧数据（{legacy}），请先执行迁移：\n"
              f"  python3 server/tools/migrate_legacy.py --data-dir {data_root} --apply",
              file=sys.stderr)
        return 1
    existing = registry.get_user_by_name(data_root, name)
    try:
        if existing is None:
            created = registry.create_user(data_root, name, "admin", password=password)
            space = created.get("space")
            if space:
                space_dir = storage.ensure_space_dir(space, data_root, registry.all_spaces(data_root))
                storage.ensure_member_dir(space_dir, created["user"]["id"])
            print(f"管理员 {name} 已创建（数据目录：{data_root}）。")
        else:
            if existing.get("role") != "admin":
                print(f"{name} 不是管理员账号", file=sys.stderr)
                return 1
            registry.change_password(data_root, existing["id"], password)
            print(f"管理员 {name} 密码已更新（数据目录：{data_root}）。API key 不受影响。")
    except Exception as error:  # noqa: BLE001 - CLI 兜底
        print(f"重置失败：{error}", file=sys.stderr)
        return 1
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="sg-mem 记忆服务（FastAPI + Uvicorn）")
    parser.add_argument("--data-dir", default=None, help="记忆库目录")
    parser.add_argument("--host", default=None, help="监听地址，默认 127.0.0.1")
    parser.add_argument("--port", type=int, default=None, help="监听端口，默认 31799")
    parser.add_argument("--config", default=None, help="JSON 配置文件路径")
    parser.add_argument("--reset-admin-password", metavar="NAME", default=None,
                        help="重置管理员密码后退出（交互输入新密码；可配合 --password 或 SG_MEM_ADMIN_PASSWORD）")
    parser.add_argument("--password", default=None,
                        help="配合 --reset-admin-password 使用的非交互密码（默认读环境变量 SG_MEM_ADMIN_PASSWORD）")
    args = parser.parse_args(argv)
    config = resolve_config(args)
    if args.reset_admin_password:
        password = args.password or os.environ.get("SG_MEM_ADMIN_PASSWORD") or ""
        if not password:
            password = getpass.getpass("新密码（至少 6 位）：")
            if password != getpass.getpass("再输一次："):
                print("两次输入的密码不一致", file=sys.stderr)
                return 1
        return reset_admin_password(config, str(args.reset_admin_password), password)
    server = serve(config)
    start_auto_restart()
    print(f"sg-mem service listening on http://{config['host']}:{config['port']} "
          f"(data={config['data_dir']}, auto-restart=on)", flush=True)
    try:
        server.run()
    finally:
        process.clear_pid(config["data_dir"], only_pid=os.getpid())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
