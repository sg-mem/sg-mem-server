"""路径锚点：所有依赖包位置的代码都从这里取，避免各自拼 ``__file__``。"""

from __future__ import annotations

from pathlib import Path


SERVER_DIR = Path(__file__).resolve().parents[1]
#: 仓库根目录（``server/`` 的上一级）
REPO_ROOT = SERVER_DIR.parent
#: 管理台 SPA 产物目录
WEB_ADMIN_DIR = SERVER_DIR / "static" / "admin"
