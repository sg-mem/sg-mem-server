"""人物画像（soul）：静态的性格 / 价值观 / 语气 / 默认行为偏好。

与记忆条目的区别：

- **不是记忆条目**：不参与检索、蒸馏、捕获、`MEMORY.md` 总览，也不按类型分目录；
- **每层一个文件**：`user/<uid>/SOUL.md`（个人画像）或 `public/SOUL.md`（团队画像）；
- **召回方式**：会话开始时随 `memory/recall` 一并返回，由客户端当作「人物画像」注入，
  不与具体记忆片段混在一起。

文件是纯 Markdown；`updated` 取文件 mtime，不写入 front-matter，避免被记忆解析器当成条目。
"""

from __future__ import annotations

import contextlib
import datetime
import os
import re
import tempfile
import threading
from typing import Any

from server.repositories import memory_store


SOUL_FILE = "SOUL.md"
MAX_SOUL_CHARS = 20_000
LAYERS = ("self", "space")
HISTORY_KEEP = 20
_LOCK_GUARD = threading.Lock()
_LOCKS: dict[str, threading.RLock] = {}


def _lock_for(path: str) -> threading.RLock:
    with _LOCK_GUARD:
        return _LOCKS.setdefault(path, threading.RLock())


@contextlib.contextmanager
def locked(space_root: str, layer: str, user_id: str):
    """同一层画像的读-改-写串行锁（合并/覆盖/回滚共用）。"""
    with _lock_for(soul_path(space_root, layer, user_id)):
        yield


def soul_path(space_root: str, layer: str, user_id: str) -> str:
    base = (memory_store.public_dir(space_root) if layer == "space"
            else memory_store.member_dir(space_root, user_id))
    return os.path.join(base, SOUL_FILE)


def _iso_mtime(path: str) -> str:
    stamp = os.stat(path).st_mtime
    return datetime.datetime.fromtimestamp(stamp).astimezone().isoformat(timespec="seconds")


def normalize(content: Any) -> tuple[str | None, str | None]:
    """校验并归一提交内容；返回 ``(text, error)``。"""
    if not isinstance(content, str):
        return None, "content 必须是字符串。"
    text = content.replace("\r\n", "\n").strip()
    if text == "":
        return None, "content 不能为空。"
    if len(text) > MAX_SOUL_CHARS:
        return None, f"画像最多 {MAX_SOUL_CHARS} 字符。"
    return text, None


def read_soul(space_root: str, layer: str, user_id: str) -> dict[str, Any]:
    """读一层画像；文件不存在或为空都返回 ``exists:false``。"""
    layer = layer if layer in LAYERS else "self"
    path = soul_path(space_root, layer, user_id)
    if not os.path.isfile(path):
        return {"exists": False, "layer": layer, "content": "", "updated": None, "charCount": 0}
    try:
        with open(path, "r", encoding="utf-8") as handle:
            content = handle.read().replace("\r\n", "\n").strip()
        updated = _iso_mtime(path)
    except OSError:
        return {"exists": False, "layer": layer, "content": "", "updated": None, "charCount": 0}
    return {"exists": bool(content), "layer": layer, "content": content,
            "updated": updated, "charCount": len(content)}


def history_dir(space_root: str, layer: str, user_id: str) -> str:
    safe = re.sub(r"[^A-Za-z0-9_.-]", "_", user_id or "unknown")
    return os.path.join(space_root, ".state", "soul_history", f"{layer}-{safe}")


def _archive(space_root: str, layer: str, user_id: str, content: str) -> None:
    """把旧画像存进 `state/soul_history/<layer>-<uid>/`，只保留最近 N 版。"""
    text = content.strip()
    if not text:
        return
    directory = history_dir(space_root, layer, user_id)
    os.makedirs(directory, exist_ok=True)
    stamp = datetime.datetime.now().astimezone().strftime("%Y%m%d-%H%M%S-%f")
    path = os.path.join(directory, f"{stamp}.md")
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text + "\n")
    try:
        names = sorted(os.listdir(directory), reverse=True)
    except OSError:
        return
    for old in names[HISTORY_KEEP:]:
        try:
            os.remove(os.path.join(directory, old))
        except OSError:
            pass


def list_history(space_root: str, layer: str, user_id: str) -> list[dict[str, Any]]:
    directory = history_dir(space_root, layer, user_id)
    rows: list[dict[str, Any]] = []
    try:
        names = sorted(os.listdir(directory), reverse=True)
    except FileNotFoundError:
        return rows
    for name in names:
        if not name.endswith(".md"):
            continue
        path = os.path.join(directory, name)
        try:
            rows.append({"name": name, "updatedAt": _iso_mtime(path),
                         "bytes": os.path.getsize(path)})
        except OSError:
            continue
    return rows


def read_version(space_root: str, layer: str, user_id: str, name: str) -> dict[str, Any] | None:
    if not re.fullmatch(r"[0-9]{8}-[0-9]{6}-[0-9]{6}\.md", str(name or "")):
        return None
    path = os.path.join(history_dir(space_root, layer, user_id), name)
    if not os.path.isfile(path):
        return None
    with open(path, "r", encoding="utf-8") as handle:
        content = handle.read().replace("\r\n", "\n").strip()
    return {"name": name, "content": content, "updatedAt": _iso_mtime(path),
            "bytes": os.path.getsize(path)}


def write_soul(space_root: str, layer: str, user_id: str, content: Any) -> dict[str, Any]:
    """写一层画像；空内容表示清空（删除文件）。写入前把旧稿归档。"""
    layer = layer if layer in LAYERS else "self"
    if not isinstance(content, str):
        return {"ok": False, "message": "content 必须是字符串。"}
    text = content.replace("\r\n", "\n").strip()
    if len(text) > MAX_SOUL_CHARS:
        return {"ok": False, "message": f"画像最多 {MAX_SOUL_CHARS} 字符。"}
    path = soul_path(space_root, layer, user_id)
    with _lock_for(path):
        previous = ""
        if os.path.isfile(path):
            try:
                with open(path, "r", encoding="utf-8") as handle:
                    previous = handle.read().replace("\r\n", "\n").strip()
            except OSError:
                previous = ""
        if previous and previous != text:
            _archive(space_root, layer, user_id, previous)
        if text == "":
            try:
                os.remove(path)
            except FileNotFoundError:
                pass
            return {"ok": True, "exists": False, "layer": layer, "charCount": 0, "updated": None}
        os.makedirs(os.path.dirname(path), exist_ok=True)
        handle, temp = tempfile.mkstemp(prefix=".SOUL.", suffix=".tmp", dir=os.path.dirname(path))
        try:
            with os.fdopen(handle, "w", encoding="utf-8") as stream:
                stream.write(text + "\n")
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temp, path)
        finally:
            if os.path.exists(temp):
                os.remove(temp)
        return {"ok": True, "exists": True, "layer": layer, "charCount": len(text),
                "updated": _iso_mtime(path)}
