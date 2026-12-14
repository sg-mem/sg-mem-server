"""对话自动捕获：DSH 插件在 turn/end 上报，服务端脱敏后落 JSONL。

存储：``<data>/captures/YYYY-MM-DD.jsonl``，一行一条轮次记录：

```json
{"receivedAt":"...","sessionId":"...","turn":3,"cwd":"...","title":"...",
 "projectId":"github.com-sg-mem-dsh-sg-mem-client","server":"laptop","pwd":"/data/ai/sg-mem/dsh-sg-mem-client",
 "messages":[{"role":"user","content":"...","time":...}], "redacted":["SK"]}
```

- 捕获不依赖 LLM：LLM 关着也照存原文（脱敏后）。
- 蒸馏是可选后处理：``capture.autoDistill=true`` 且 ``llm.enabled=true`` 才自动跑；
  失败只写 note，捕获本身仍算成功。
- 作用域：``projectId`` / ``server`` / ``pwd`` 由 ``scope.from_payload`` 解析；``project_id``
  留空时按客户端送来的 ``project_hint`` 推导 —— 捕获原文必须能按项目回溯（W11）。
"""

from __future__ import annotations

import datetime
import json
import os
import threading

from server.core import redact
from server.domain import distill
from server.domain import scope as scope_utils


_LOCK = threading.Lock()
DEFAULT_MAX_CHARS = 4000


def iso_now() -> str:
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def captures_dir(space_dir: str, user_id: str) -> str:
    return os.path.join(space_dir, "user", str(user_id), "captures")


def capture_path(space_dir: str, user_id: str, day: str | None = None) -> str:
    day = day or datetime.datetime.now().astimezone().strftime("%Y-%m-%d")
    return os.path.join(captures_dir(space_dir, user_id), f"{day}.jsonl")


def store_capture(space_dir: str, user_id: str, payload: dict,
                  capture_config: dict | None = None, llm_config: dict | None = None,
                  *, author_name: str | None = None) -> dict:
    """校验 + 脱敏 + 追加落盘；返回 ``{ok, stored, path, redacted, note?}``。"""
    capture_config = capture_config or {}
    if capture_config.get("enabled") is False:
        return {"ok": False, "stored": 0, "note": "捕获已关闭（capture.enabled=false）"}
    session_id = str(payload.get("sessionId") or "").strip()
    if session_id == "":
        return {"ok": False, "stored": 0, "note": "sessionId 不能为空"}
    raw_messages = payload.get("messages")
    if not isinstance(raw_messages, list) or not raw_messages:
        return {"ok": True, "stored": 0, "note": "没有可捕获的消息"}

    max_chars = int(capture_config.get("maxMessageChars") or DEFAULT_MAX_CHARS)
    messages, kinds = redact.redact_messages(raw_messages, max_chars)
    if not messages:
        return {"ok": True, "stored": 0, "note": "脱敏后没有可存储的消息"}

    record = {
        "receivedAt": iso_now(),
        "sessionId": session_id,
        "turn": payload.get("turn"),
        "cwd": str(payload.get("cwd") or ""),
        "title": str(payload.get("title") or ""),
        "source": str(payload.get("source") or "dsh"),
        "messages": messages,
        "redacted": kinds,
    }
    # 作用域（W11/D4）：捕获原文必须能按项目/机器回溯；project_id 留空时按
    # 客户端送来的 project_hint 在服务端推导（与 recall/write 同一份规则）。
    scope_info = scope_utils.from_payload(payload)
    if scope_info["projectId"]:
        record["projectId"] = scope_info["projectId"]
    if scope_info["server"]:
        record["server"] = scope_info["server"]
    if scope_info["pwd"]:
        record["pwd"] = scope_info["pwd"]
    record["author"] = str(user_id)
    if author_name:
        record["authorName"] = str(author_name)
    path = capture_path(space_dir, user_id)
    os.makedirs(captures_dir(space_dir, user_id), exist_ok=True)
    with _LOCK:
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")

    note = None
    if kinds:
        note = f"已脱敏 {', '.join(kinds)}"
    result = {"ok": True, "stored": len(messages), "path": path, "redacted": kinds,
              "projectId": record.get("projectId"), "scope": scope_info}

    if capture_config.get("autoDistill") is True:
        transcript = "\n".join(f"{m['role']}: {m['content']}" for m in messages)
        try:
            distilled = distill.distill(transcript, {**(llm_config or {}), "space_dir": space_dir,
                                                     "author": user_id, "authorName": author_name,
                                                     "layer": "self"},
                                        source=f"capture:{session_id}")
            result["distilled"] = distilled.get("written") or []
            if distilled.get("note"):
                note = "；".join(filter(None, [note, distilled["note"]]))
        except Exception as error:  # noqa: BLE001 - 自动蒸馏失败不影响捕获
            note = "；".join(filter(None, [note, f"自动蒸馏失败：{error}"]))
    if note:
        result["note"] = note
    return result


def list_captures(space_dir: str, user_ids: list[str], *, day: str | None = None,
                  limit: int = 50, max_chars: int = 4000) -> list[dict]:
    """按用户/日期读捕获原文（最近优先），供后台浏览与 agent 检索复用。"""
    limit = max(1, min(200, int(limit)))
    rows: list[dict] = []
    for user_id in user_ids:
        directory = captures_dir(space_dir, user_id)
        try:
            names = sorted(name for name in os.listdir(directory) if name.endswith(".jsonl"))
        except FileNotFoundError:
            continue
        if day:
            names = [name for name in names if name == f"{day}.jsonl"]
        else:
            names = names[-30:]
        for name in reversed(names):
            try:
                with open(os.path.join(directory, name), "r", encoding="utf-8") as handle:
                    lines = handle.readlines()
            except OSError:
                continue
            for line in reversed(lines):
                if len(rows) >= limit:
                    break
                try:
                    record = json.loads(line)
                except json.JSONDecodeError:
                    continue
                messages = []
                for message in record.get("messages") or []:
                    if not isinstance(message, dict):
                        continue
                    content = str(message.get("content") or "")
                    messages.append({"role": message.get("role") or "user",
                                     "content": content[:max_chars],
                                     "time": message.get("time")})
                rows.append({
                    "user": user_id,
                    "day": name[:-6],
                    "sessionId": record.get("sessionId"),
                    "turn": record.get("turn"),
                    "title": record.get("title") or "",
                    "cwd": record.get("cwd") or "",
                    "source": record.get("source") or "",
                    "receivedAt": record.get("receivedAt"),
                    "redacted": record.get("redacted") or [],
                    "messages": messages,
                })
            if len(rows) >= limit:
                break
    rows.sort(key=lambda item: str(item.get("receivedAt") or ""), reverse=True)
    return rows


def count_captures(space_dir: str, user_ids: list[str] | None = None) -> dict:
    """统计可见成员捕获行数/文件数（health 与 GUI 用）。"""
    if user_ids is None:
        user_ids = []
        directory = os.path.join(space_dir, "user")
        try:
            user_ids = sorted(name for name in os.listdir(directory)
                              if os.path.isdir(os.path.join(directory, name)))
        except FileNotFoundError:
            return {"lines": 0, "files": 0}
    total = 0
    files = 0
    for user_id in user_ids:
        directory = captures_dir(space_dir, user_id)
        try:
            names = sorted(os.listdir(directory))
        except FileNotFoundError:
            continue
        for name in names:
            if not name.endswith(".jsonl"):
                continue
            files += 1
            try:
                with open(os.path.join(directory, name), "r", encoding="utf-8") as handle:
                    total += sum(1 for _ in handle)
            except OSError:
                continue
    return {"lines": total, "files": files}
