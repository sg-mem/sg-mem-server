"""URI 与磁盘路径的互相换算（不含 IO）。"""

from __future__ import annotations

import os
from typing import Any

from .types import LAYER_SELF, LAYER_SPACE, SCAN_SUBDIRS


def member_dir(space_root: str, user_id: str) -> str:
    return os.path.join(space_root, "user", str(user_id))


def public_dir(space_root: str) -> str:
    return os.path.join(space_root, "public")


def library_dir(space_root: str, layer: str, user_id: str | None) -> tuple[str, str]:
    """返回 ``(library_base, uri_prefix)``。"""
    if layer == LAYER_SPACE:
        return public_dir(space_root), "public"
    if not user_id:
        raise ValueError("self 层必须指定 user_id")
    return member_dir(space_root, user_id), f"user/{user_id}"


def parse_uri(space_root: str, uri: str) -> dict[str, Any] | None:
    """把空间相对 uri 解析成 ``{path, layer, author, rel, prefix}``；非法返回 None。"""
    text = str(uri or "").strip().replace("\\", "/")
    if not text or text.startswith("/") or "\x00" in text:
        return None
    parts = text.split("/")
    if any(part in ("", ".", "..") for part in parts):
        return None
    if not text.endswith(".md"):
        return None
    if parts[0] == "user" and len(parts) >= 4:
        layer, author = LAYER_SELF, parts[1]
        rel_parts = parts[2:]
        prefix = f"user/{author}"
    elif parts[0] == "public" and len(parts) >= 3:
        layer, author = LAYER_SPACE, None
        rel_parts = parts[1:]
        prefix = "public"
    else:
        return None
    rel = "/".join(rel_parts)
    if not any(rel == sub or rel.startswith(sub + "/") for sub in SCAN_SUBDIRS):
        return None
    root = os.path.normpath(space_root)
    full = os.path.normpath(os.path.join(root, *parts))
    if not full.startswith(root + os.sep):
        return None
    return {"path": full, "layer": layer, "author": author, "rel": rel, "prefix": prefix}


def to_uri(space_root: str, path: str) -> str | None:
    try:
        rel = os.path.relpath(path, space_root)
    except ValueError:
        return None
    if rel == "." or rel.startswith(".."):
        return None
    return rel.replace(os.sep, "/")


def library_for_uri(space_root: str, uri: str) -> tuple[str, str, str | None]:
    parsed = parse_uri(space_root, uri)
    if parsed is None:
        raise ValueError("uri 非法")
    base = public_dir(space_root) if parsed["layer"] == LAYER_SPACE else member_dir(space_root, parsed["author"])
    return base, parsed["rel"], parsed["author"]
