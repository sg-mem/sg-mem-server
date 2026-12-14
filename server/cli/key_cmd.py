"""API key 命令：key list。"""

from __future__ import annotations

import typer

from server.repositories import db
from server.repositories import registry

from .app import app
from .common import all_spaces, data_dir, emit, options, resolve_space


key_app = typer.Typer(help="API key 查看", no_args_is_help=True)
app.add_typer(key_app, name="key")


@key_app.command("list")
def key_list(ctx: typer.Context) -> None:
    """列出 API key（不输出明文 token）。"""
    state = options(ctx)
    data_root = data_dir(state)
    db.init_db(data_root)
    space = None
    if state.get("space") or len(all_spaces(data_root)) == 1:
        space = resolve_space(state, data_root, None)
    keys = registry.list_keys(data_root, space_id=space["id"] if space else None)
    rows = [[key["id"], key["name"], key.get("ownerName"), key["hint"], key["status"],
             key["createdAt"], key["lastUsedAt"],
             ",".join(grant["spaceId"] for grant in key.get("grants") or [])]
            for key in keys]
    emit(state, keys, headers=["id", "名称", "所属用户", "提示", "状态", "创建时间",
                                "最近使用", "授权空间"], rows=rows)
