"""CLI 公共 helper：全局选项、配置解析、表格输出、空间与身份。

命令模块只调用这里的函数，不直接拼配置路径或权限对象。
"""

from __future__ import annotations

import argparse
import getpass
import json
import os
import unicodedata
from typing import Any, NoReturn, Optional

import typer

from server.core import config as config_module
from server.domain import access
from server.repositories import registry
from server.repositories import storage


DEFAULTS: dict[str, Any] = {
    "data_dir": None,
    "config": None,
    "space": None,
    "json": False,
    "yes": False,
}


def options(ctx: typer.Context) -> dict[str, Any]:
    """取全局选项字典（回调未执行时回落到默认值）。"""
    if not isinstance(ctx.obj, dict):
        ctx.obj = dict(DEFAULTS)
    return ctx.obj


def json_enabled(state: dict[str, Any]) -> bool:
    return bool(state.get("json")) or os.environ.get("SG_MEM_CLI_JSON", "").strip() in {"1", "true", "yes"}


def load_config(state: dict[str, Any]) -> dict[str, Any]:
    args = argparse.Namespace(data_dir=state.get("data_dir"), host=None, port=None,
                              config=state.get("config"))
    return config_module.resolve_config(args)


def data_dir(state: dict[str, Any]) -> str:
    return str(load_config(state)["data_dir"])


def dump(payload: Any) -> str:
    return json.dumps(payload, ensure_ascii=False, indent=2, default=str)


def emit(state: dict[str, Any], payload: Any, *, text: Optional[str] = None,
         headers: Optional[list[str]] = None,
         rows: Optional[list[list[Any]]] = None) -> None:
    """统一输出：``--json`` 走 JSON 信封，否则打印表格或文本。"""
    if json_enabled(state):
        typer.echo(dump({"ok": True, "data": payload}))
        return
    if headers is not None:
        typer.echo(table(headers, rows or []))
        return
    if text is not None:
        typer.echo(text)
        return
    typer.echo(dump(payload))


def fail(state: dict[str, Any], message: str, *, code: int = 1,
         error: str = "cli_error") -> NoReturn:
    if json_enabled(state):
        typer.echo(dump({"ok": False, "error": error, "message": message}))
    typer.echo(f"错误：{message}", err=True)
    raise typer.Exit(code)


def _width(value: Any) -> int:
    text = "-" if value is None else str(value)
    return sum(2 if unicodedata.east_asian_width(ch) in "WF" else 1 for ch in text)


def _cell(value: Any, width: int) -> str:
    text = "-" if value is None else str(value)
    return text + " " * max(0, width - _width(text))


def table(headers: list[str], rows: list[list[Any]]) -> str:
    """等宽文本表格（中文按 2 列宽对齐）。"""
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


SENSITIVE = {"apikey", "apikeyenv", "password", "token", "secret", "clientsecret"}


def is_sensitive(key: Any) -> bool:
    name = str(key).lower()
    return name in SENSITIVE or name.endswith("apikey") or name.endswith("secret")


def redact(value: Any) -> Any:
    """递归脱敏（``config show`` 用）。"""
    if isinstance(value, dict):
        return {key: ("<redacted>" if is_sensitive(key) else redact(item))
                for key, item in value.items()}
    if isinstance(value, list):
        return [redact(item) for item in value]
    return value


def all_spaces(data_root: str) -> list[dict[str, Any]]:
    return registry.list_spaces(data_root, view="all")


def resolve_space(state: dict[str, Any], data_root: str, ref: Optional[str]) -> dict[str, Any]:
    """按 id/名称解析空间；缺省时要求唯一空间。"""
    ref = ref or state.get("space")
    spaces = all_spaces(data_root)
    if ref:
        for space in spaces:
            if space["id"] == ref or space["name"] == ref:
                return space
        fail(state, f"空间不存在：{ref}")
    if len(spaces) == 1:
        return spaces[0]
    if not spaces:
        fail(state, "还没有任何空间，请先执行 sg-mem-server init")
    listing = ", ".join(f"{space['id']}({space['name']})" for space in spaces[:10])
    fail(state, f"存在多个空间，请用 --space 指定：{listing}")


def build_identity(data_root: str, space: dict[str, Any], *,
                   actor: Optional[str] = None) -> tuple[access.SpaceIdentity, str]:
    """构造运维身份（本地直连，按空间 owner 的最高权限）。"""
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


def space_context(state: dict[str, Any], data_root: str) -> dict[str, Any]:
    """当前空间的 ``{space, identity, space_dir}`` 组合。"""
    space = resolve_space(state, data_root, None)
    identity, space_dir = build_identity(data_root, space)
    return {"space": space, "identity": identity, "space_dir": space_dir}


def ask_password() -> str:
    """交互输入新密码（两次校验 + 最小长度）。"""
    first = getpass.getpass("密码（至少 6 位）：")
    second = getpass.getpass("再输一次：")
    if first != second:
        typer.echo("两次输入的密码不一致", err=True)
        raise typer.Exit(1)
    if len(first) < 6:
        typer.echo("密码至少 6 位", err=True)
        raise typer.Exit(1)
    return first
