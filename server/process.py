"""进程控制：PID 文件、信号投递与健康探测。

只依赖标准库，供 ``sg-mem-server`` CLI 与 ``serve`` 共用。

设计要点（与 systemd/Docker 解耦）：

- 服务启动时把自身 PID 写到 ``<data_root>/state/serve.pid``，退出时清理；
- ``restart`` 投递 ``SIGHUP``（服务端 handler 用 ``os.execv`` 重新执行自己，PID 不变）；
- ``stop`` 投递 ``SIGTERM``（uvicorn 内置优雅退出）；
- 进程管理器（systemd/Docker）决定进程退出后是否再拉起，本模块不关心。
"""

from __future__ import annotations

import json
import os
import signal
import sys
import time
import urllib.error
import urllib.request
from typing import Any


class NotRunning(RuntimeError):
    """PID 文件不存在或进程已退出。"""


def pid_path(data_root: str) -> str:
    return os.path.join(data_root, "state", "serve.pid")


def _atomic_write(path: str, payload: dict[str, Any]) -> None:
    directory = os.path.dirname(path)
    os.makedirs(directory, exist_ok=True)
    tmp = f"{path}.tmp.{os.getpid()}"
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False)
    os.replace(tmp, path)


def write_pid(data_root: str, *, host: str | None = None, port: int | None = None,
              argv: list[str] | None = None) -> dict[str, Any]:
    payload = {
        "pid": os.getpid(),
        "startedAt": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "host": host,
        "port": port,
        "argv": list(argv if argv is not None else sys.argv),
    }
    _atomic_write(pid_path(data_root), payload)
    return payload


def read_pid(data_root: str) -> dict[str, Any] | None:
    try:
        with open(pid_path(data_root), "r", encoding="utf-8") as handle:
            parsed = json.load(handle)
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(parsed, dict) or not isinstance(parsed.get("pid"), int):
        return None
    return parsed


def is_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True  # 存在但不属于当前用户
    return True


def clear_pid(data_root: str, *, only_pid: int | None = None) -> None:
    """删除 PID 文件；``only_pid`` 给定时只在内容匹配时删除（避免误删新进程的）。"""
    current = read_pid(data_root)
    if current is not None and only_pid is not None and current.get("pid") != only_pid:
        return
    try:
        os.remove(pid_path(data_root))
    except FileNotFoundError:
        pass


def status(data_root: str) -> dict[str, Any]:
    info = read_pid(data_root)
    if info is None:
        return {"running": False, "pid": None, "stale": False}
    alive = is_alive(int(info["pid"]))
    return {
        "running": alive,
        "pid": int(info["pid"]),
        "stale": not alive,
        "startedAt": info.get("startedAt"),
        "argv": info.get("argv"),
    }


def send(data_root: str, sig: int, *, label: str) -> int:
    """向服务进程投递信号；未运行或没有权限时抛 ``NotRunning``/``PermissionError``。"""
    info = status(data_root)
    if not info["running"]:
        raise NotRunning(label)
    pid = int(info["pid"])
    try:
        os.kill(pid, sig)
    except PermissionError as error:
        raise PermissionError(f"没有权限向 PID {pid} 发送信号：{error}") from error
    return pid


def health_url(host: str, port: int) -> str:
    probe_host = "127.0.0.1" if host in {"0.0.0.0", "", "::"} else host
    return f"http://{probe_host}:{int(port)}/health"


def health(host: str, port: int, *, timeout: float = 1.0) -> dict[str, Any] | None:
    url = health_url(host, port)
    try:
        with urllib.request.urlopen(url, timeout=timeout) as response:
            raw = response.read().decode("utf-8", "replace")
    except (urllib.error.URLError, OSError):
        return None
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        return None
    return parsed if isinstance(parsed, dict) else None


def wait_until(condition, *, timeout: float, interval: float = 0.2) -> bool:
    deadline = time.monotonic() + max(0.0, timeout)
    while True:
        if condition():
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(interval)
