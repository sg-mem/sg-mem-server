"""空间/成员目录初始化与空间规则文件读写。"""

from __future__ import annotations

import datetime
import hashlib
import os
import re
from typing import Any

from .files import _atomic_write
from .markdown import iso_time
from .overview import _render_library_overview
from .paths import member_dir, public_dir
from .repo import _LOCK
from .templates import RESOURCE_POLICY_MD, RULES_DISTILL_MD, RULES_EXPERIENCE_MD, RULES_README_MD, RULES_SKILLS_MD, RULES_WIKI_MD, SPACE_AGENTS_MD, SPACE_README_MD


def _ensure_library(base: str) -> list[str]:
    created: list[str] = []
    for sub in ["memories/preferences", "memories/entities", "memories/events",
                "memories/experiences", "resources/notes", "resources/inbox",
                "decisions", "skills"]:
        path = os.path.join(base, *sub.split("/"))
        if not os.path.isdir(path):
            os.makedirs(path, exist_ok=True)
            created.append(sub)
    if not os.path.exists(os.path.join(base, "MEMORY.md")):
        _render_library_overview(base)
        created.append("MEMORY.md")
    return created


def ensure_member_layout(space_root: str, user_id: str) -> dict[str, Any]:
    base = member_dir(space_root, user_id)
    created = _ensure_library(base)
    return {"library": base, "created": created}


def ensure_space_layout(space_root: str) -> dict[str, Any]:
    """建空间根文件、规则与 ``public/`` 库；不预建成员目录。"""
    os.makedirs(space_root, exist_ok=True)
    created: list[str] = []
    files = {
        "README.md": SPACE_README_MD,
        "AGENTS.md": SPACE_AGENTS_MD,
        "RESOURCE_POLICY.md": RESOURCE_POLICY_MD,
        "rules/README.md": RULES_README_MD,
        "rules/experience.md": RULES_EXPERIENCE_MD,
        "rules/wiki.md": RULES_WIKI_MD,
        "rules/distill.md": RULES_DISTILL_MD,
        "rules/skills.md": RULES_SKILLS_MD,
    }
    for name, content in files.items():
        path = os.path.join(space_root, *name.split("/"))
        if os.path.exists(path):
            continue
        _atomic_write(path, content)
        created.append(name)
    created.extend(_ensure_library(public_dir(space_root)))
    return {"space_dir": space_root, "created": created}


def rules_dir(space_root: str) -> str:
    return os.path.join(space_root, "rules")


def list_rules(space_root: str) -> list[dict[str, Any]]:
    """列出空间规则文件（不含 README），带 sha256/大小/更新时间。"""
    directory = rules_dir(space_root)
    result: list[dict[str, Any]] = []
    try:
        names = sorted(os.listdir(directory))
    except FileNotFoundError:
        return result
    for name in names:
        if not name.endswith(".md") or name == "README.md":
            continue
        path = os.path.join(directory, name)
        if not os.path.isfile(path):
            continue
        with open(path, "rb") as handle:
            raw = handle.read()
        result.append({
            "name": name[:-3],
            "file": name,
            "bytes": len(raw),
            "sha256": hashlib.sha256(raw).hexdigest(),
            "updatedAt": datetime.datetime.fromtimestamp(os.path.getmtime(path)).astimezone().isoformat(timespec="seconds"),
        })
    return result


def read_rule(space_root: str, name: str) -> dict[str, Any] | None:
    name = str(name or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]+", name):
        return None
    path = os.path.join(rules_dir(space_root), f"{name}.md")
    if not os.path.isfile(path):
        return None
    with open(path, "r", encoding="utf-8") as handle:
        text = handle.read()
    raw = text.encode("utf-8")
    return {"name": name, "content": text, "sha256": hashlib.sha256(raw).hexdigest(),
            "updatedAt": datetime.datetime.fromtimestamp(os.path.getmtime(path)).astimezone().isoformat(timespec="seconds")}


def write_rule(space_root: str, name: str, content: str) -> dict[str, Any]:
    name = str(name or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]+", name):
        raise ValueError("规则名只能包含字母、数字、下划线、连字符")
    if name == "README":
        raise ValueError("README 不能通过规则接口覆盖")
    path = os.path.join(rules_dir(space_root), f"{name}.md")
    if not os.path.isfile(path):
        raise ValueError(f"规则不存在：{name}")
    text = str(content or "")
    if not text.strip():
        raise ValueError("规则内容不能为空")
    with _LOCK:
        _atomic_write(path, text)
    raw = text.encode("utf-8")
    return {"name": name, "sha256": hashlib.sha256(raw).hexdigest(),
            "bytes": len(raw), "updatedAt": iso_time()}
