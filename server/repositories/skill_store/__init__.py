"""技能存储：两层路径、meta.json、版本文件、检索与状态转换。

设计（见 ``AiWork/skill-system-design.md``）：

- 真源是文件：``<layer>/skills/<name>/meta.json`` + ``versions/vN.md``；
- ``meta.json`` 记录状态、版本索引、证据与策展来源；
- 进程内按技能串行锁 + 原子写；单进程部署假设；
- ``runtime.db`` 只记使用信号（``usage.py``），不建技能索引表。
"""

from __future__ import annotations

from .layout import (
    LAYERS,
    LAYER_SELF,
    LAYER_SPACE,
    ensure_layout,
    meta_path,
    normalize_name,
    skill_dir,
    skills_root,
    validate_name,
    version_path,
)
from .meta import (
    now_iso,
    open_version,
    published_version,
    read_meta,
    version_entry,
    write_meta,
)
from .read import (
    list_skills,
    published_skill,
    read_skill,
    read_version,
    scan_published,
    summary,
)
from .repo import (
    add_evidence,
    archive_current,
    create_draft,
    edit_version,
    publish_version,
    reject_version,
    rollback_to,
    submit_version,
    update_draft,
)
from .search import search_skills
from .usage import cleanup_usage, record_usage, usage_stats

__all__ = [
    "LAYERS", "LAYER_SELF", "LAYER_SPACE",
    "ensure_layout", "meta_path", "normalize_name", "skill_dir", "skills_root",
    "validate_name", "version_path",
    "now_iso", "open_version", "published_version", "read_meta", "version_entry", "write_meta",
    "list_skills", "published_skill", "read_skill", "read_version", "scan_published", "summary",
    "add_evidence", "archive_current", "create_draft", "edit_version", "publish_version",
    "reject_version", "rollback_to", "submit_version", "update_draft",
    "search_skills", "cleanup_usage", "record_usage", "usage_stats",
]
