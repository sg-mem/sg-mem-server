"""召回作用域：server / pwd / project_id 的归一、匹配与「找回组织策略」。

只做**纯字符串**归一（不碰文件系统、不调 git、不抛），与 dsh-prime-memory 的
ADR-0009 同取向：拿不到就 fail-open，不阻断召回或写入。

约定：

- ``server``：记忆来源机器 / 服务实例的逻辑标识（由客户端填，服务端只过滤与回显）；
- ``pwd``：会话工作目录，归一为 ``/`` 分隔、Windows 盘符小写、去尾斜杠；
- ``project_id``：项目作用域，优先级最高。显式值直接用；留空时按客户端送来的
  ``project_hint``（``git_remote`` / ``git_dir`` 原文）**在服务端推导**（D6 修订）：
  归一化规则只有这一份，dsh / CLI / MCP 都不重写。

三档「找回组织策略」（``scopeMode``，按作用域层级切分）：

| 档 | 内容 |
|---|---|
| ``workspace`` | 只有本工作区（``project_id`` / ``pwd`` 命中） |
| ``mixed`` | 本工作区为主 + 本机、用户级各一小份兜底（默认） |
| ``full`` | 工作区 + 本机 + 用户三层都参与，按层排序取满 |

三档**都不含其他工作区 / 其他机器**的条目。
"""

from __future__ import annotations

import re
from typing import Any


SCOPE_KEYS = ("server", "pwd", "projectId")

# 三档召回范围（`scopeMode` 的取值就是 `STRATEGIES` 的键）。
SCOPE_MODES = ("workspace", "mixed", "full")
DEFAULT_SCOPE_MODE = "mixed"

# 层名（排序与配额用）。
TIER_WORKSPACE = "workspace"
TIER_MACHINE = "machine"
TIER_USER = "user"

# 项目身份归一：小写、非 [a-z0-9.] 换 "-"、折叠、去首尾。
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


def normalize_mode(raw: Any) -> str | None:
    """把 ``scopeMode`` 归一成枚举；空值取默认，非法返回 None（由路由拒绝）。"""
    text = str(raw or "").strip().lower()
    if not text:
        return DEFAULT_SCOPE_MODE
    return text if text in SCOPE_MODES else None


def tier_of(entry: dict[str, Any], scope: dict[str, Any]) -> str | None:
    """把条目归到一层；不属于任何可用层（例如别的工作区）返回 None。

    优先级与作用域匹配一致：project_id > pwd > server > 未标注（用户级）。
    有 project_id/pwd 但与本工作区不一致 ⇒ 别的项目，任何档位都不要。
    """
    project = scope.get("projectId") or ""
    pwd = scope.get("pwd") or ""
    server = scope.get("server") or ""
    entry_project_id = entry_project(entry)
    entry_pwd_text = entry_pwd(entry)
    entry_server_id = entry_server(entry)

    # 没有工作区维度（只按机器检索 / 完全没有作用域）：按机器层与用户级分层。
    if not project and not pwd:
        if entry_server_id:
            return TIER_MACHINE if (server and entry_server_id == server) else None
        if entry_project_id or entry_pwd_text:
            return None
        return TIER_USER

    # 项目维度先判：两边都有 project_id 且不一致 ⇒ 别的项目，任何档位都不要。
    if project and entry_project_id and entry_project_id != project:
        return None
    # 目录维度：两边都有 pwd 且不一致，且没有项目命中 ⇒ 别的目录。
    if pwd and entry_pwd_text and entry_pwd_text != pwd and not (project and entry_project_id == project):
        return None
    if (project and entry_project_id == project) or (pwd and entry_pwd_text == pwd):
        return TIER_WORKSPACE
    if entry_project_id or entry_pwd_text:
        return None  # 标了项目/目录但对不上
    if entry_server_id:
        return TIER_MACHINE if (server and entry_server_id == server) else None
    return TIER_USER


def _take(rows: list[dict[str, Any]], count: int) -> list[dict[str, Any]]:
    return rows[:max(0, count)]


def _strategy_workspace(buckets: dict[str, list[dict[str, Any]]],
                        limit: int) -> tuple[list[dict[str, Any]], bool]:
    """只本工作区：不拿本机/用户级兜底。"""
    return _take(buckets[TIER_WORKSPACE], limit), False


def _strategy_mixed(buckets: dict[str, list[dict[str, Any]]],
                    limit: int) -> tuple[list[dict[str, Any]], bool]:
    """本工作区为主 + 本机/用户级各一小份兜底（``max(1, limit // 4)`` 条）。"""
    quota = max(1, limit // 4)
    rows = _take(buckets[TIER_WORKSPACE], limit)
    room = limit - len(rows)
    if room > 0:
        rows = rows + _take(buckets[TIER_MACHINE], min(quota, room))
    room = limit - len(rows)
    if room > 0:
        rows = rows + _take(buckets[TIER_USER], min(quota, room))
    return rows, len(rows) > min(len(buckets[TIER_WORKSPACE]), limit)


def _strategy_full(buckets: dict[str, list[dict[str, Any]]],
                   limit: int) -> tuple[list[dict[str, Any]], bool]:
    """工作区 + 本机 + 用户三层按层拼接，取满 ``limit``。"""
    rows = buckets[TIER_WORKSPACE] + buckets[TIER_MACHINE] + buckets[TIER_USER]
    # `full` 本来就是三层都取，不算"兜底"。
    return _take(rows, limit), False


# 三种找回组织策略（`scopeMode` 的取值就是它的键）。
STRATEGIES = {
    "workspace": _strategy_workspace,
    "mixed": _strategy_mixed,
    "full": _strategy_full,
}


def filter_entries(entries: list[dict[str, Any]], scope: dict[str, Any], *,
                   limit: int, mode: str = DEFAULT_SCOPE_MODE) -> tuple[list[dict[str, Any]], bool]:
    """按 ``mode`` 选择组织策略，返回 (按层排序的条目, 是否用了跨层兜底)。

    分层先做（``tier_of``）：别的项目 / 别的机器的条目在任何策略下都不会进来。
    """
    buckets: dict[str, list[dict[str, Any]]] = {
        TIER_WORKSPACE: [], TIER_MACHINE: [], TIER_USER: [],
    }
    for entry in entries:
        tier = tier_of(entry, scope)
        if tier is not None:
            buckets[tier].append(entry)
    strategy = STRATEGIES.get(mode, _strategy_mixed)
    return strategy(buckets, limit)
