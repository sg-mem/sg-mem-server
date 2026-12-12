"""召回作用域：server / pwd / project_id 的归一与匹配。

只做**纯字符串**归一（不碰文件系统、不调 git、不抛），与 dsh-prime-memory 的
ADR-0009 同取向：拿不到就 fail-open，不阻断召回或写入。

约定：

- ``server``：记忆来源机器 / 服务实例的逻辑标识（由客户端填，服务端只过滤与回显）；
- ``pwd``：会话工作目录，归一为 ``/`` 分隔、Windows 盘符小写、去尾斜杠；
- ``project_id``：显式项目标识，优先级最高。
"""

from __future__ import annotations

import re
from typing import Any

SCOPE_KEYS = ("server", "pwd", "projectId")


def normalize_server(raw: Any) -> str:
    return str(raw or "").strip()


def normalize_project(raw: Any) -> str:
    return str(raw or "").strip()


def canonical_pwd(raw: Any) -> str:
    """把工作目录归一成可比较的字符串；空/非法返回空串。"""
    text = str(raw or "").strip()
    if not text:
        return ""
    text = text.replace("\\", "/")
    if re.match(r"^[A-Za-z]:", text):
        text = text.lower()
    text = re.sub(r"/+", "/", text)
    if len(text) > 1 and text.endswith("/"):
        text = text[:-1]
    return text


def from_payload(payload: dict[str, Any]) -> dict[str, Any]:
    """解析请求里的作用域；优先级 project_id > pwd > server。"""
    project = normalize_project(payload.get("project_id") or payload.get("projectId"))
    pwd = canonical_pwd(payload.get("pwd"))
    server = normalize_server(payload.get("server"))
    if project:
        source = "project_id"
    elif pwd:
        source = "pwd"
    elif server:
        source = "server"
    else:
        source = "global"
    return {"server": server, "pwd": pwd, "projectId": project, "source": source}


def entry_project(entry: dict[str, Any]) -> str:
    return normalize_project(entry.get("projectId"))


def entry_pwd(entry: dict[str, Any]) -> str:
    return canonical_pwd(entry.get("pwd"))


def entry_server(entry: dict[str, Any]) -> str:
    return normalize_server(entry.get("server"))


def is_unscoped(entry: dict[str, Any]) -> bool:
    return not (entry_project(entry) or entry_pwd(entry) or entry_server(entry))


def matches(entry: dict[str, Any], scope: dict[str, Any]) -> bool:
    """按优先级只看一个维度：project_id > pwd > server。"""
    if scope.get("projectId"):
        return entry_project(entry) == scope["projectId"]
    if scope.get("pwd"):
        return entry_pwd(entry) == scope["pwd"]
    if scope.get("server"):
        return entry_server(entry) == scope["server"]
    return True


def filter_entries(entries: list[dict[str, Any]], scope: dict[str, Any], *,
                   limit: int, strict: bool = False) -> tuple[list[dict[str, Any]], bool]:
    """返回 (命中条目, 是否用了未标注作用域的全局兜底)。"""
    if scope.get("source") == "global":
        return entries, False
    scoped = [entry for entry in entries if matches(entry, scope)]
    if strict or len(scoped) >= limit:
        return scoped, False
    seen = {entry.get("uri") for entry in scoped}
    fallback = [entry for entry in entries
                if entry.get("uri") not in seen and is_unscoped(entry)]
    return scoped + fallback, bool(fallback)
