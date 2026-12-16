"""运维级 CLI（Typer）。

命令按域拆在同级 ``*_cmd.py``，本文件只负责注册与导出：

- ``serve_cmd``：服务生命周期（serve/restart/stop/status/version）
- ``init_cmd``：初始化与配置（init/migrate-legacy/config）
- ``user_cmd`` / ``key_cmd``：账号与密钥
- ``space_cmd``：空间与成员
- ``memory_cmd``：记忆查询
- ``skill_cmd``：技能查询/结晶/校验/导出
- ``admin_cmd``：运维观测（stats/observability/capture/audit）

运行：``python -m server``（或仓库根目录的 ``./sg-mem-server``）。
"""

from __future__ import annotations

from . import (  # noqa: F401  导入即注册命令
    admin_cmd,
    init_cmd,
    key_cmd,
    memory_cmd,
    skill_cmd,
    serve_cmd,
    space_cmd,
    user_cmd,
)
from .app import VERSION, app, main

__all__ = ["app", "main", "VERSION"]
