"""技能读取：列表、版本正文、已发布扫描。"""

from __future__ import annotations

import datetime
import hashlib
import os
from typing import Any

from server.core.errors import ApiError

from .layout import (
    LAYER_SPACE,
    meta_path,
    skill_dir,
    skills_root,
    version_path,
)
from .meta import (
    OPEN_STATUSES,
    open_version,
    published_version,
    read_meta,
    version_entry,
)


STATUS_PRIORITY = {"in_review": 0, "draft": 1, "published": 2, "rejected": 3, "archived": 4}


def _sha256(path: str) -> str:
    with open(path, "rb") as handle:
        return "sha256:" + hashlib.sha256(handle.read()).hexdigest()


def _aggregate_status(meta: dict[str, Any]) -> str:
    versions = meta.get("versions") or []
    if not versions:
        return "draft"
    statuses = {str(item.get("status") or "") for item in versions}
    if "in_review" in statuses:
        return "in_review"
    if "draft" in statuses:
        return "draft"
    if "published" in statuses:
        return "published"
    if "rejected" in statuses:
        return "rejected"
    return "archived"


def _latest(meta: dict[str, Any]) -> dict[str, Any] | None:
    versions = meta.get("versions") or []
    return max(versions, key=lambda item: int(item.get("version") or 0), default=None)


def _counts(item: dict[str, Any] | None) -> tuple[int, int, float | None]:
    if not item:
        return 0, 0, None
    evidence = item.get("evidence") or []
    sessions = {str(row.get("sessionId")) for row in evidence if row.get("sessionId")}
    confidence = item.get("confidence")
    return (len(evidence), len(sessions),
            float(confidence) if isinstance(confidence, (int, float)) else None)


def summary(meta: dict[str, Any]) -> dict[str, Any]:
    """把 meta 压成列表/检索用的摘要。"""
    published = published_version(meta)
    opened = open_version(meta)
    latest = _latest(meta)
    evidence_count, session_count, confidence = _counts(opened or published or latest)
    return {
        "name": meta.get("name"),
        "layer": meta.get("layer") or LAYER_SPACE,
        "ownerUserId": meta.get("ownerUserId"),
        "title": meta.get("title"),
        "description": meta.get("description"),
        "tags": list(meta.get("tags") or []),
        "status": _aggregate_status(meta),
        "currentVersion": int(published.get("version") or 0) if published else 0,
        "latestVersion": int(latest.get("version") or 0) if latest else 0,
        "draftVersion": int(opened.get("version") or 0) if opened else 0,
        "evidenceCount": evidence_count,
        "sessionCount": session_count,
        "confidence": confidence,
        "createdAt": meta.get("createdAt"),
        "updatedAt": meta.get("updatedAt"),
    }


def list_skills(space_dir: str, layer: str, owner_user_id: str | None = None, *,
                include_unpublished: bool = False) -> list[dict[str, Any]]:
    root = skills_root(space_dir, layer, owner_user_id)
    try:
        names = sorted(os.listdir(root))
    except FileNotFoundError:
        return []
    rows: list[dict[str, Any]] = []
    for name in names:
        if name.startswith("."):
            continue
        path = os.path.join(root, name)
        if not os.path.isdir(path):
            continue
        meta = read_meta(os.path.join(path, "meta.json"))
        if meta is None:
            continue
        if not include_unpublished and published_version(meta) is None:
            continue
        rows.append(summary(meta))
    rows.sort(key=lambda item: str(item.get("updatedAt") or ""), reverse=True)
    return rows


def read_skill(space_dir: str, layer: str, owner_user_id: str | None,
               name: str) -> dict[str, Any] | None:
    try:
        path = meta_path(space_dir, layer, owner_user_id, name)
    except ValueError:
        return None
    meta = read_meta(path)
    if meta is None:
        return None
    return {"meta": meta, "path": path, "dir": skill_dir(space_dir, layer, owner_user_id, name)}


def read_version(space_dir: str, layer: str, owner_user_id: str | None,
                 name: str, version: int, *, verify: bool = True) -> dict[str, Any] | None:
    loaded = read_skill(space_dir, layer, owner_user_id, name)
    if loaded is None:
        return None
    meta = loaded["meta"]
    item = version_entry(meta, int(version))
    if item is None:
        return None
    path = version_path(space_dir, layer, owner_user_id, name, int(version))
    try:
        with open(path, "r", encoding="utf-8") as handle:
            content = handle.read()
    except OSError:
        return None
    if verify:
        expected = str(item.get("hash") or "")
        actual = _sha256(path)
        if expected and expected != actual:
            raise ApiError("skill_corrupted", f"技能文件校验失败：{name} v{version}")
    return {
        "name": meta.get("name"),
        "layer": meta.get("layer") or layer,
        "ownerUserId": meta.get("ownerUserId"),
        "title": meta.get("title"),
        "description": meta.get("description"),
        "tags": list(meta.get("tags") or []),
        "version": int(item.get("version") or 0),
        "status": item.get("status"),
        "content": content,
        "hash": item.get("hash"),
        "createdAt": item.get("createdAt"),
        "publishedAt": item.get("publishedAt"),
        "evidence": [dict(row) for row in item.get("evidence") or []],
        "confidence": item.get("confidence"),
    }


def published_skill(space_dir: str, layer: str, owner_user_id: str | None,
                    name: str) -> dict[str, Any] | None:
    loaded = read_skill(space_dir, layer, owner_user_id, name)
    if loaded is None:
        return None
    item = published_version(loaded["meta"])
    if item is None:
        return None
    return read_version(space_dir, layer, owner_user_id, name, int(item["version"]))


def scan_published(space_dir: str, scopes: list[tuple[str, str | None]]) -> list[dict[str, Any]]:
    """扫描给定作用域的已发布技能，带正文，供检索/召回。"""
    rows: list[dict[str, Any]] = []
    for layer, owner in scopes:
        for item in list_skills(space_dir, layer, owner):
            if item.get("status") != "published" or not item.get("currentVersion"):
                continue
            try:
                loaded = read_version(space_dir, layer, owner, str(item["name"]),
                                      int(item["currentVersion"]))
            except ApiError:
                continue
            if loaded is None:
                continue
            merged = dict(item)
            merged["content"] = loaded["content"]
            merged["publishedAt"] = loaded.get("publishedAt")
            rows.append(merged)
    rows.sort(key=lambda item: str(item.get("updatedAt") or ""), reverse=True)
    return rows


def iso_ms(value: str | None) -> float:
    try:
        return datetime.datetime.fromisoformat(str(value)).timestamp() * 1000
    except (TypeError, ValueError):
        return 0.0
