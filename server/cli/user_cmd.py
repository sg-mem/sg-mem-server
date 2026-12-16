"""用户命令：user list / get / password。"""

from __future__ import annotations

from typing import Any, Optional

import typer

from server.repositories import db
from server.repositories import registry

from .app import app
from .common import ask_password, data_dir, emit, fail, options, table


user_app = typer.Typer(help="用户查看与改密", no_args_is_help=True)
app.add_typer(user_app, name="user")


def find_user(state: dict[str, Any], data_root: str, ref: str) -> dict[str, Any]:
    user = registry.get_user_by_name(data_root, ref) or registry.get_user(data_root, ref)
    if user is None:
        fail(state, f"用户不存在：{ref}")
    return user


@user_app.command("list")
def user_list(ctx: typer.Context) -> None:
    """列出全部用户。"""
    state = options(ctx)
    data_root = data_dir(state)
    db.init_db(data_root)
    users = registry.list_users(data_root)
    payload = users
    rows = [[user["id"], user["name"], user.get("nickname"), user["role"], user["status"],
             user.get("spaceCount"), user.get("keyCount"), user.get("lastLoginAt")]
            for user in users]
    emit(state, payload,
          headers=["id", "用户名", "昵称", "角色", "状态", "空间数", "key 数", "最近登录"],
          rows=rows)


@user_app.command("get")
def user_get(ctx: typer.Context, ref: str = typer.Argument(..., help="用户名或 id")) -> None:
    """查看单个用户及其所属空间。"""
    state = options(ctx)
    data_root = data_dir(state)
    user = find_user(state, data_root, ref)
    spaces = registry.list_spaces(data_root, view="mine", user_id=user["id"])
    payload = {"user": user, "spaces": spaces}
    rows = [[space["id"], space["name"], space["status"]] for space in spaces]
    text = table(["id", "用户名", "昵称", "角色", "状态"],
                  [[user["id"], user["name"], user.get("nickname"), user["role"], user["status"]]])
    text += "\n\n所属空间：\n" + table(["空间 id", "名称", "状态"], rows)
    emit(state, payload, text=text)


@user_app.command("password")
def user_password(
    ctx: typer.Context,
    ref: str = typer.Argument(..., help="用户名或 id"),
    password: Optional[str] = typer.Option(None, "--password", help="非交互密码（缺省交互输入）"),
) -> None:
    """重置/设置用户密码（服务停止时也可用）。"""
    state = options(ctx)
    data_root = data_dir(state)
    user = find_user(state, data_root, ref)
    secret = password or ask_password()
    try:
        registry.change_password(data_root, user["id"], secret, actor_user_id=None)
    except Exception as error:  # noqa: BLE001
        fail(state, str(error))
    emit(state, {"id": user["id"], "name": user["name"]}, text=f"用户 {user['name']} 的密码已更新")
