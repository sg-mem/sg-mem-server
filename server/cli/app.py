"""CLI 应用装配：Typer 实例、全局选项与进程入口。

命令模块各自 ``from .app import app`` 后声明 ``@app.command()``；
本文件不导入它们，注册由 :mod:`server.cli` 统一完成。
"""

from __future__ import annotations

from typing import Optional

import typer

from server import __version__


VERSION = __version__

app = typer.Typer(
    name="sg-mem-server",
    help="sg-mem 记忆服务运维命令（运维级，免鉴权；直接读写 data_root）。",
    no_args_is_help=True,
    add_completion=True,
    context_settings={"help_option_names": ["-h", "--help"]},
)


@app.callback()
def root_options(
    ctx: typer.Context,
    data_dir: Optional[str] = typer.Option(None, "--data-dir", help="数据目录（data_root）"),
    config_path: Optional[str] = typer.Option(None, "--config", help="JSON 配置文件路径"),
    space: Optional[str] = typer.Option(None, "--space", help="空间 id 或名称"),
    json_mode: bool = typer.Option(False, "--json", help="stdout 只输出 JSON"),
    yes: bool = typer.Option(False, "--yes", help="跳过确认"),
) -> None:
    """全局选项必须写在子命令之前，例如：``sg-mem-server --json stats``。"""
    ctx.obj = {"data_dir": data_dir, "config": config_path, "space": space,
               "json": json_mode, "yes": yes}


def main(argv: Optional[list[str]] = None) -> int:
    try:
        app(args=argv, prog_name="sg-mem-server")
    except SystemExit as exit_error:
        return int(exit_error.code or 0)
    return 0
