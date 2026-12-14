"""空间与成员命令：space list / get / stats，member list。"""

from __future__ import annotations

import typer

from server.domain import access
from server.domain import capture
from server.repositories import db
from server.repositories import memory_store
from server.repositories import registry
from server.repositories import storage

from .app import app
from .common import all_spaces, data_dir, emit, options, resolve_space, space_context


space_app = typer.Typer(help="空间查看", no_args_is_help=True)
app.add_typer(space_app, name="space")


@space_app.command("list")
def space_list(ctx: typer.Context) -> None:
    """列出全部空间（含回收站状态）。"""
    state = options(ctx)
    data_root = data_dir(state)
    db.init_db(data_root)
    spaces = all_spaces(data_root)
    rows = [[space["id"], space["name"], space.get("ownerName"), space["status"],
             space["storageMode"], space.get("updatedAt")] for space in spaces]
    emit(state, spaces, headers=["id", "名称", "owner", "状态", "存储模式", "更新时间"],
          rows=rows)


@space_app.command("get")
def space_get(ctx: typer.Context) -> None:
    """查看当前（或 --space 指定）空间详情。"""
    state = options(ctx)
    data_root = data_dir(state)
    space = resolve_space(state, data_root, None)
    members = registry.list_members(data_root, space["id"])
    context = space_context(state, data_root)
    disk = storage.directory_stats(context["space_dir"])
    payload = {"space": space, "spaceDir": context["space_dir"],
               "memberCount": len(members), "disk": disk}
    rows = [["id", space["id"]], ["名称", space["name"]], ["owner", space.get("ownerName")],
            ["状态", space["status"]], ["存储模式", space["storageMode"]],
            ["存储路径", space["storagePath"]], ["成员数", len(members)],
            ["占用", f"{disk['bytes'] / 1024 / 1024:.2f} MB（{disk['files']} 文件）"]]
    emit(state, payload, headers=["项目", "值"], rows=rows)


@space_app.command("stats")
def space_stats(ctx: typer.Context) -> None:
    """当前空间条目统计。"""
    state = options(ctx)
    data_root = data_dir(state)
    context = space_context(state, data_root)
    stat = memory_store.space_stats(context["space_dir"],
                                    access.libraries(context["space_dir"], context["identity"]))
    disk = storage.directory_stats(context["space_dir"])
    counts = capture.count_captures(context["space_dir"])
    payload = {"spaceId": context["space"]["id"], "stats": stat, "disk": disk, "captures": counts}
    rows = [["条目数", stat["entries"]], ["字节", stat["bytes"]], ["最后更新", stat["lastUpdated"]],
            ["文件数", disk["files"]], ["占用", f"{disk['bytes'] / 1024 / 1024:.2f} MB"],
            ["捕获行数", counts.get("lines")]]
    rows += [[f"类型 {key}", value] for key, value in sorted(stat["perType"].items())]
    emit(state, payload, headers=["项目", "值"], rows=rows)


member_app = typer.Typer(help="空间成员", no_args_is_help=True)
space_app.add_typer(member_app, name="member")


@member_app.command("list")
def space_member_list(ctx: typer.Context) -> None:
    """列出当前空间成员。"""
    state = options(ctx)
    data_root = data_dir(state)
    space = resolve_space(state, data_root, None)
    members = registry.list_members(data_root, space["id"])
    rows = [[member["userId"], member.get("name"), member["role"], member["memoryAccess"],
             member["joinedAt"], "是" if member.get("disabled") else ""] for member in members]
    emit(state, members, headers=["userId", "名称", "角色", "记忆可见", "加入时间", "禁用"],
          rows=rows)
