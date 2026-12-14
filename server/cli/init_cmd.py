"""初始化与配置命令：init / migrate-legacy / config。"""

from __future__ import annotations

import os
from typing import Optional

import typer

from server.core.config import default_config_path
from server.repositories import db
from server.repositories import registry
from server.tools import migrate_legacy as migrate_tool

from .app import app
from .common import ask_password, data_dir, emit, fail, load_config, options, redact


@app.command()
def init(
    ctx: typer.Context,
    name: str = typer.Option("admin", "--name", help="管理员用户名"),
    password: Optional[str] = typer.Option(None, "--password", help="非交互密码（缺省交互输入）"),
    no_space: bool = typer.Option(False, "--no-space", help="不创建初始空间"),
) -> None:
    """空库初始化首个管理员（服务未运行时也可执行）。"""
    state = options(ctx)
    data_root = data_dir(state)
    legacy = os.path.join(data_root, "users.json")
    if os.path.isfile(legacy):
        fail(state, f"检测到旧注册表 {legacy}；请先 sg-mem-server migrate-legacy --apply")
    db.init_db(data_root)
    existing = registry.list_users(data_root)
    if existing:
        fail(state, f"已有 {len(existing)} 个用户，不能重复初始化；新增用户请用 user create")
    secret = password or ask_password()
    try:
        result = registry.create_user(data_root, name, "admin", secret, with_space=not no_space)
    except Exception as error:  # noqa: BLE001
        fail(state, str(error))
    payload = {"user": result["user"], "space": result.get("space")}
    emit(state, payload, text=f"管理员 {name} 已创建（数据目录：{data_root}）")


config_app = typer.Typer(help="配置查看（只读）", no_args_is_help=True)
app.add_typer(config_app, name="config")


@config_app.command("path")
def config_path_cmd(ctx: typer.Context) -> None:
    """显示默认配置文件路径。"""
    state = options(ctx)
    emit(state, {"configPath": default_config_path()}, text=default_config_path())


@config_app.command("show")
def config_show(ctx: typer.Context) -> None:
    """显示生效配置及其来源（敏感字段脱敏）。"""
    state = options(ctx)
    config = load_config(state)
    payload = {
        "configPath": config.get("config_path"),
        "dataDir": config.get("data_dir"),
        "host": config.get("host"),
        "port": config.get("port"),
        "providers": redact(config.get("providers") or {}),
        "providerDefaults": config.get("providerDefaults") or {},
        "defaults": config.get("defaults") or {},
    }
    rows = [["配置路径", payload["configPath"]], ["数据目录", payload["dataDir"]],
            ["host", payload["host"]], ["port", payload["port"]]]
    providers_cfg = payload["providers"]
    emb = providers_cfg.get("embedding") or []
    llm = providers_cfg.get("llm") or []
    rows.append(["embedding 服务商", f"{len(emb)} 个"])
    rows.append(["llm 服务商", f"{len(llm)} 个"])
    emit(state, payload, headers=["项目", "值"], rows=rows)


@app.command("migrate-legacy")
def migrate_legacy(
    ctx: typer.Context,
    apply_: bool = typer.Option(False, "--apply", help="真正执行迁移（默认只做 dry-run）"),
    dry_run: bool = typer.Option(False, "--dry-run", help="只报告，不改动（默认行为）"),
) -> None:
    """迁移旧 users.json / users/<id>/ 到记忆空间模型（先停服务）。"""
    state = options(ctx)
    data_root = data_dir(state)
    module = migrate_tool
    argv = ["--data-dir", data_root]
    if apply_ and not dry_run:
        argv.append("--apply")
    code = module.main(argv)
    raise typer.Exit(code)
