"""MEMORY.md 总览渲染。"""

from __future__ import annotations

import os
from typing import Any

from .files import _atomic_write, _list_markdown
from .markdown import iso_time, short_date
from .paths import library_dir
from .read import _read_entry_file
from .templates import MEMORY_MD_HEADER
from .types import LAYER_SELF, LAYER_SPACE, SCAN_SUBDIRS, UNPUBLISHED_STATUS


def render_overview(space_root: str, layer: str = LAYER_SELF, user_id: str | None = None) -> dict[str, Any]:
    base, _ = library_dir(space_root, layer, user_id)
    return _render_library_overview(base)


def _render_library_overview(base: str) -> dict[str, Any]:
    entries: list[dict[str, Any]] = []
    for sub in SCAN_SUBDIRS:
        directory = os.path.join(base, *sub.split("/"))
        for path in _list_markdown(directory):
            rel = os.path.relpath(path, base).replace(os.sep, "/")
            entry = _read_entry_file(path, rel, layer=LAYER_SELF, author=None)
            if entry is not None and entry.get("reviewStatus") not in UNPUBLISHED_STATUS:
                entries.append(entry)
    entries.sort(key=lambda item: item["updatedAt"], reverse=True)
    memories = [entry for entry in entries if entry["type"] != "decision"]
    decisions = [entry for entry in entries if entry["type"] == "decision"]
    counts: dict[str, int] = {}
    for entry in memories:
        counts[entry["type"]] = counts.get(entry["type"], 0) + 1

    lines = [MEMORY_MD_HEADER.rstrip("\n"), "", "## 概况", ""]
    lines.append(f"- 记忆条目：{len(memories)} 条")
    per_type = [f"{name} {count}" for name, count in sorted(counts.items())]
    if per_type:
        lines.append(f"- 分类：{' / '.join(per_type)}")
    lines.append(f"- 决策记录：{len(decisions)} 条")
    lines.append(f"- 更新：{iso_time()}")
    lines.extend(["", "## 决策", "", "<!-- decisions -->"])
    if decisions:
        for decision in decisions:
            lines.append(render_decision_line(decision))
    else:
        lines.extend(["", "（还没有决策记录）"])
    lines.extend(["", "## 记忆", "", "<!-- memories -->"])
    if memories:
        for entry in memories[:50]:
            lines.append(render_memory_line(entry))
        if len(memories) > 50:
            lines.append(f"- …（另有 {len(memories) - 50} 条，用 memory_list 查看）")
    else:
        lines.extend(["", "（还没有记忆条目）"])
    lines.append("")
    path = os.path.join(base, "MEMORY.md")
    _atomic_write(path, "\n".join(lines))
    return {"ok": True, "path": path, "entries": len(memories), "decisions": len(decisions)}


def overview_text(entries: list[dict[str, Any]]) -> str:
    """按可见条目合成总览文本（不写盘，避免返回他人文件）。"""
    memories = [entry for entry in entries if entry["type"] != "decision"]
    decisions = [entry for entry in entries if entry["type"] == "decision"]
    lines = ["# 可见记忆总览", ""]
    lines.append(f"- 可见条目：{len(memories)} 条记忆 / {len(decisions)} 条决策")
    lines.append("- 分层：`self` = 个人层，`space` = 空间共享层")
    lines.extend(["", "## 决策", ""])
    if decisions:
        for decision in decisions[:50]:
            lines.append(render_decision_line(decision))
    else:
        lines.append("（还没有决策记录）")
    lines.extend(["", "## 记忆", ""])
    if memories:
        for entry in memories[:100]:
            layer = "共享" if entry["layer"] == LAYER_SPACE else "个人"
            tags = "" if not entry["tags"] else f" · #{' #'.join(entry['tags'])}"
            lines.append(f"- {short_date(entry['created'])} · [{entry['title']}]({entry['uri']}) · {entry['type']} · {layer}{tags}")
    else:
        lines.append("（还没有记忆条目）")
    lines.append("")
    return "\n".join(lines)


def render_memory_line(entry: dict[str, Any]) -> str:
    tags = "" if not entry["tags"] else f" · #{' #'.join(entry['tags'])}"
    return f"- {short_date(entry['created'])} · [{entry['title']}]({entry['uri']}) · {entry['type']}{tags}"


def render_decision_line(entry: dict[str, Any]) -> str:
    answer = " + ".join(entry.get("selected") or entry.get("answer") or []) or "（文本结论）"
    confidence = f"，置信度 {entry['confidence']}" if isinstance(entry.get("confidence"), float) else ""
    return f"- {short_date(entry['created'])} · [{entry['title']}]({entry['uri']}) → {answer}{confidence}"
