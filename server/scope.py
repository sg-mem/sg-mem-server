"""召回作用域：server / pwd / project_id 的归一与匹配。

只做**纯字符串**归一（不碰文件系统、不调 git、不抛），与 dsh-prime-memory 的
ADR-0009 同取向：拿不到就 fail-open，不阻断召回或写入。

约定：

- ``server``：记忆来源机器 / 服务实例的逻辑标识（由客户端填，服务端只过滤与回显）；
- ``pwd``：会话工作目录，归一为 ``/`` 分隔、Windows 盘符小写、去尾斜杠；
- ``project_id``：项目作用域，优先级最高。显式值直接用；留空时按客户端送来的
  ``project_hint``（``git_remote`` / ``git_dir`` 原文）**在服务端推导**（D6 修订）：
  归一化规则只有这一份，dsh / CLI / MCP 都不重写。
"""

from __future__ import annotations

import re
from typing import Any

SCOPE_KEYS = ("server", "pwd", "projectId")

# 项目身份归一：小写、非 [a-z0-9] 换 "-"、折叠、去首尾。
_PROJECT_SEPARATOR = re.compile(r"[^a-z0-9.]+")
_SCHEME = re.compile(r"^[a-z+]+://", re.I)
_USER = re.compile(r"^[^@/]+@")
_PORT = re.compile(r":\d+(?=/|$)")
_GIT_SUFFIX = re.compile(r"\.git$", re.I)
_LEADING_SLASHES = re.compile(r"^/+")


def normalize_server(raw: Any) -> str:
    return str(raw or "").strip()


def normalize_project(raw: Any) -> str:
    return str(raw or "").strip()


def project_identity(raw: Any, *, remote: bool = False) -> str:
    """把 git 身份归一成 project id；空/非法返回空串。

    ``git@github.com:sg-mem/dsh-sg-mem-client.git`` ->
    ``github.com-sg-mem-dsh-sg-mem-client``。
    """
    text = str(raw or "").strip()
    if not text:
        return ""
    if remote:
        text = _SCHEME.sub("", text)
        text = _USER.sub("", text)
        text = _LEADING_SLASHES.sub("", text)
        text = _PORT.sub("", text)
        text = _GIT_SUFFIX.sub("", text)
    return _PROJECT_SEPARATOR.sub("-", text.lower()).strip("-.")


def resolve_project(payload: dict[str, Any]) -> tuple[str, str]:
    """解析项目作用域，返回 ``(project_id, via)``。

    - 显式 ``project_id`` 永远优先，跳过推导；
    - 留空时按 ``project_hint`` 的 ``git_remote`` -> ``git_dir`` 顺序推导，
      取不到就返回空（作用域退回 ``pwd`` / ``server``）；
    - ``via`` 取值：``project_id`` / ``hint:git_remote`` / ``hint:git_dir`` / ``""``。
    """
    explicit = normalize_project(payload.get("project_id") or payload.get("projectId"))
    if explicit:
        return explicit, "project_id"
    hint = payload.get("project_hint")
    if isinstance(hint, dict):
        for key, remote in (("git_remote", True), ("git_dir", False)):
            value = project_identity(hint.get(key), remote=remote)
            if value:
                return value, f"hint:{key}"
    return "", ""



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
    """解析请求里的作用域；优先级 project_id > pwd > server。

    ``project_id`` 留空时按 ``project_hint`` 推导（推导在这里，客户端只给料）。
    """
    project, project_via = resolve_project(payload)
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
    return {"server": server, "pwd": pwd, "projectId": project, "source": source,
            "projectVia": project_via or None}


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
