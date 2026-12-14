"""条目读取：单文件解析、扫描与按 URI 读取。"""

from __future__ import annotations

import datetime
import os
from typing import Any

from .files import _list_markdown
from .markdown import _first_heading, iso_time, parse_frontmatter
from .paths import parse_uri
from .types import LAYER_SELF, LAYER_SPACE, MEMORY_TYPES, SCAN_SUBDIRS, TYPE_DIRS, UNPUBLISHED_STATUS


def _read_entry_file(path: str, uri: str, *, layer: str, author: str | None,
                     author_name: str | None = None) -> dict[str, Any] | None:
    try:
        with open(path, "r", encoding="utf-8") as handle:
            raw = handle.read()
        info = os.stat(path)
    except OSError:
        return None
    meta, body = parse_frontmatter(raw)
    entry_type = _normalize_type(meta.get("type"), uri)
    if entry_type is None:
        return None
    title = str(meta.get("title") or "").strip() or _first_heading(body) or os.path.basename(path)[:-3]
    created = str(meta.get("created") or iso_time(datetime.datetime.fromtimestamp(info.st_mtime)))
    updated = str(meta.get("updated") or iso_time(datetime.datetime.fromtimestamp(info.st_mtime)))
    try:
        updated_at = datetime.datetime.fromisoformat(updated).timestamp() * 1000
    except ValueError:
        updated_at = info.st_mtime * 1000
    return {
        "uri": uri,
        "path": path,
        "id": str(meta.get("id") or os.path.basename(path)[:-3]),
        "type": entry_type,
        "title": title,
        "tags": [str(tag) for tag in meta.get("tags") or []] if isinstance(meta.get("tags"), list) else [],
        "created": created,
        "updated": updated,
        "updatedAt": updated_at,
        "source": str(meta.get("source")) if meta.get("source") is not None else None,
        "confidence": float(meta["confidence"]) if isinstance(meta.get("confidence"), (int, float)) else None,
        "links": [str(link) for link in meta.get("links") or []] if isinstance(meta.get("links"), list) else [],
        "question": str(meta.get("question")) if meta.get("question") is not None else None,
        "answer": [str(item) for item in meta["answer"]] if isinstance(meta.get("answer"), list) else None,
        "selected": [str(item) for item in meta["selected"]] if isinstance(meta.get("selected"), list) else None,
        "layer": str(meta.get("layer") or layer),
        "author": str(meta.get("author") or author or ""),
        "authorName": str(meta.get("authorName") or author_name or ""),
        "copiedFrom": str(meta.get("copiedFrom")) if meta.get("copiedFrom") else None,
        "derived": bool(meta.get("derived")) if meta.get("derived") is not None else False,
        "sources": [str(item) for item in meta.get("sources") or []] if isinstance(meta.get("sources"), list) else [],
        "reviewStatus": str(meta.get("reviewStatus")) if meta.get("reviewStatus") else None,
        "rulesVersion": str(meta.get("rulesVersion")) if meta.get("rulesVersion") else None,
        "distilledAt": str(meta.get("distilledAt")) if meta.get("distilledAt") else None,
        "publishedAt": str(meta.get("publishedAt")) if meta.get("publishedAt") else None,
        "server": str(meta.get("server")) if meta.get("server") else None,
        "pwd": str(meta.get("pwd")) if meta.get("pwd") else None,
        "projectId": str(meta.get("projectId")) if meta.get("projectId") else None,
        "body": body,
        "size": info.st_size,
    }


def _normalize_type(entry_type: Any, uri: str) -> str | None:
    if isinstance(entry_type, str) and entry_type in MEMORY_TYPES:
        return entry_type
    rel = uri.split("/", 1)[1] if uri.startswith("public/") else "/".join(uri.split("/")[2:])
    for name, directory in TYPE_DIRS.items():
        if rel.startswith(directory + "/") or rel == directory:
            return name
    if rel.startswith("resources/"):
        return "note"
    return None


def scan_entries(space_root: str, libraries: list[dict[str, Any]],
                 *, include_unpublished: bool = False) -> list[dict[str, Any]]:
    """扫描给定 libraries 的条目；调用方通过 libraries 决定可见范围。"""
    entries: list[dict[str, Any]] = []
    for library in libraries:
        base = library["base"]
        prefix = library["prefix"]
        layer = library.get("layer") or (LAYER_SPACE if prefix == "public" else LAYER_SELF)
        author = library.get("author")
        author_name = library.get("authorName")
        for sub in SCAN_SUBDIRS:
            directory = os.path.join(base, *sub.split("/"))
            for path in _list_markdown(directory):
                rel = os.path.relpath(path, base).replace(os.sep, "/")
                uri = f"{prefix}/{rel}"
                entry = _read_entry_file(path, uri, layer=layer, author=author,
                                         author_name=author_name)
                if entry is None:
                    continue
                if (not include_unpublished and entry["layer"] == LAYER_SPACE
                        and entry.get("reviewStatus") in UNPUBLISHED_STATUS):
                    continue
                entries.append(entry)
    entries.sort(key=lambda item: item["updatedAt"], reverse=True)
    return entries


def read_entry(space_root: str, uri: str) -> dict[str, Any] | None:
    parsed = parse_uri(space_root, uri)
    if parsed is None or not os.path.isfile(parsed["path"]):
        return None
    author_name = None
    entry = _read_entry_file(parsed["path"], uri, layer=parsed["layer"],
                             author=parsed["author"], author_name=author_name)
    return entry
