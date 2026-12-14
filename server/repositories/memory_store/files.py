"""文件系统基础操作：原子写、Markdown 列举。"""

from __future__ import annotations

import os


def _atomic_write(path: str, text: str) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = f"{path}.tmp"
    with open(tmp, "w", encoding="utf-8") as handle:
        handle.write(text)
    os.replace(tmp, path)


def _list_markdown(directory: str) -> list[str]:
    files: list[str] = []
    try:
        names = os.listdir(directory)
    except FileNotFoundError:
        return files
    for name in sorted(names):
        if name.startswith("."):
            continue
        full = os.path.join(directory, name)
        if os.path.isdir(full):
            files.extend(_list_markdown(full))
        elif os.path.isfile(full) and name.endswith(".md"):
            files.append(full)
    return files
