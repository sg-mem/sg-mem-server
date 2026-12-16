"""技能写入与版本状态转换（数据层，只做读写与一致性，不判业务权限）。"""

from __future__ import annotations

import hashlib
from typing import Any

from server.core.errors import ApiError
from server.repositories.memory_store.files import _atomic_write

from .layout import meta_path, version_path
from .meta import (
    lock,
    max_version,
    new_meta,
    now_iso,
    open_version,
    published_version,
    read_meta,
    version_entry,
    write_meta,
)


def _hash(text: str) -> str:
    return "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()


def _load(space_dir: str, layer: str, owner_user_id: str | None,
          name: str) -> tuple[dict[str, Any], str]:
    path = meta_path(space_dir, layer, owner_user_id, name)
    meta = read_meta(path)
    if meta is None:
        raise ApiError("skill_not_found", f"技能不存在：{name}")
    return meta, path


def _check_expected(meta: dict[str, Any], expected_updated: str | None) -> None:
    if expected_updated is None:
        return
    if str(expected_updated) != str(meta.get("updatedAt") or ""):
        raise ApiError("conflict", "技能已被修改，请刷新后重试")


def _write_version(space_dir: str, layer: str, owner_user_id: str | None,
                   name: str, version: int, content: str) -> str:
    path = version_path(space_dir, layer, owner_user_id, name, version)
    _atomic_write(path, content)
    return _hash(content)


def _dedupe_evidence(rows: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    seen: set[tuple[str, str]] = set()
    result: list[dict[str, Any]] = []
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        uri = str(row.get("uri") or "").strip()
        if not uri:
            continue
        session = str(row.get("sessionId") or "")
        key = (uri, session)
        if key in seen:
            continue
        seen.add(key)
        result.append({
            "uri": uri,
            "sessionId": session,
            "summary": str(row.get("summary") or "")[:200],
            "at": str(row.get("at") or now_iso()),
        })
    return result


def _entry(*, version: int, status: str, content_hash: str,
           confidence: float | None, evidence: list[dict[str, Any]],
           rules_version: str, model: str, prompt_version: str,
           base_version: int | None = None, rollback_of: int | None = None,
           merged_from: list[str] | None = None, split_from: str | None = None,
           redacted: list[str] | None = None) -> dict[str, Any]:
    stamp = now_iso()
    return {
        "version": int(version),
        "status": status,
        "hash": content_hash,
        "createdAt": stamp,
        "updatedAt": stamp,
        "publishedAt": None,
        "archivedAt": None,
        "rejectedAt": None,
        "reviewedBy": None,
        "reviewNote": "",
        "baseVersion": base_version,
        "rollbackOf": rollback_of,
        "mergedFrom": list(merged_from or []),
        "splitFrom": split_from,
        "confidence": confidence,
        "evidence": evidence,
        "rulesVersion": rules_version,
        "model": model,
        "promptVersion": prompt_version,
        "redacted": list(redacted or []),
    }


def create_draft(space_dir: str, layer: str, owner_user_id: str | None, *,
                 name: str, title: str, description: str, tags: list[str],
                 content: str, evidence: list[dict[str, Any]] | None,
                 confidence: float | None, rules_version: str,
                 model: str, prompt_version: str,
                 merged_from: list[str] | None = None,
                 split_from: str | None = None,
                 redacted: list[str] | None = None) -> dict[str, Any]:
    with lock():
        path = meta_path(space_dir, layer, owner_user_id, name)
        meta = read_meta(path)
        if meta is not None and open_version(meta) is not None:
            raise ApiError("draft_exists", f"技能已有未结草稿：{name}")
        if meta is None:
            meta = new_meta(layer=layer, owner_user_id=owner_user_id, name=name,
                            title=title, description=description, tags=tags)
        else:
            meta["title"] = title
            meta["description"] = description
            meta["tags"] = list(tags)
        version = max_version(meta) + 1
        content_hash = _write_version(space_dir, layer, owner_user_id, name, version, content)
        base = int(published_version(meta).get("version") or 0) if published_version(meta) else None
        meta["versions"].append(_entry(
            version=version, status="draft", content_hash=content_hash,
            confidence=confidence, evidence=_dedupe_evidence(evidence),
            rules_version=rules_version, model=model, prompt_version=prompt_version,
            base_version=base, merged_from=merged_from, split_from=split_from,
            redacted=redacted))
        meta["updatedAt"] = now_iso()
        write_meta(path, meta)
        return {"ok": True, "meta": meta, "version": version}


def update_draft(space_dir: str, layer: str, owner_user_id: str | None, *,
                 name: str, expected_updated: str | None,
                 title: str | None = None, description: str | None = None,
                 tags: list[str] | None = None, content: str | None = None,
                 evidence: list[dict[str, Any]] | None = None,
                 confidence: float | None = None) -> dict[str, Any]:
    with lock():
        meta, path = _load(space_dir, layer, owner_user_id, name)
        _check_expected(meta, expected_updated)
        item = open_version(meta)
        if item is None:
            raise ApiError("no_open_draft", f"技能没有未结草稿：{name}")
        if item.get("status") != "draft":
            raise ApiError("version_locked", "待审核版本不能由 agent 修改，请先驳回或编辑")
        if title is not None:
            meta["title"] = title
        if description is not None:
            meta["description"] = description
        if tags is not None:
            meta["tags"] = list(tags)
        if content is not None:
            item["hash"] = _write_version(space_dir, layer, owner_user_id, name,
                                          int(item["version"]), content)
        if evidence is not None:
            merged = _dedupe_evidence([*(item.get("evidence") or []), *evidence])
            item["evidence"] = merged
        if confidence is not None:
            item["confidence"] = confidence
        item["updatedAt"] = now_iso()
        meta["updatedAt"] = now_iso()
        write_meta(path, meta)
        return {"ok": True, "meta": meta, "version": int(item["version"])}


def add_evidence(space_dir: str, layer: str, owner_user_id: str | None, *,
                 name: str, uri: str, session_id: str | None = None,
                 summary: str | None = None) -> dict[str, Any]:
    with lock():
        meta, path = _load(space_dir, layer, owner_user_id, name)
        item = open_version(meta)
        if item is None:
            raise ApiError("no_open_draft", f"技能没有未结草稿：{name}")
        merged = _dedupe_evidence([*(item.get("evidence") or []),
                                   {"uri": uri, "sessionId": session_id,
                                    "summary": summary, "at": now_iso()}])
        item["evidence"] = merged
        item["updatedAt"] = now_iso()
        meta["updatedAt"] = now_iso()
        write_meta(path, meta)
        return {"ok": True, "evidenceCount": len(merged)}


def edit_version(space_dir: str, layer: str, owner_user_id: str | None, *,
                 name: str, version: int, expected_updated: str | None = None,
                 title: str | None = None, description: str | None = None,
                 tags: list[str] | None = None, content: str | None = None,
                 evidence: list[dict[str, Any]] | None = None,
                 confidence: float | None = None) -> dict[str, Any]:
    """审核人编辑：允许改 draft/in_review；in_review 编辑后回落 draft。"""
    with lock():
        meta, path = _load(space_dir, layer, owner_user_id, name)
        _check_expected(meta, expected_updated)
        item = version_entry(meta, int(version))
        if item is None:
            raise ApiError("skill_not_found", f"版本不存在：{name} v{version}")
        if item.get("status") not in ("draft", "in_review"):
            raise ApiError("conflict", "只有草稿/待审核版本可以编辑")
        if title is not None:
            meta["title"] = title
        if description is not None:
            meta["description"] = description
        if tags is not None:
            meta["tags"] = list(tags)
        if content is not None:
            item["hash"] = _write_version(space_dir, layer, owner_user_id, name,
                                          int(version), content)
            item["redacted"] = []
        if evidence is not None:
            item["evidence"] = _dedupe_evidence(evidence)
        if confidence is not None:
            item["confidence"] = confidence
        if item.get("status") == "in_review":
            item["status"] = "draft"
        item["updatedAt"] = now_iso()
        meta["updatedAt"] = now_iso()
        write_meta(path, meta)
        return {"ok": True, "meta": meta, "version": int(version)}


def submit_version(space_dir: str, layer: str, owner_user_id: str | None, *,
                   name: str, version: int,
                   expected_updated: str | None = None) -> dict[str, Any]:
    with lock():
        meta, path = _load(space_dir, layer, owner_user_id, name)
        _check_expected(meta, expected_updated)
        item = version_entry(meta, int(version))
        if item is None:
            raise ApiError("skill_not_found", f"版本不存在：{name} v{version}")
        if item.get("status") != "draft":
            raise ApiError("conflict", "只有草稿可以提交审核")
        item["status"] = "in_review"
        item["updatedAt"] = now_iso()
        meta["updatedAt"] = now_iso()
        write_meta(path, meta)
        return {"ok": True, "meta": meta}


def publish_version(space_dir: str, layer: str, owner_user_id: str | None, *,
                    name: str, version: int, reviewed_by: str, note: str = "",
                    expected_updated: str | None = None) -> dict[str, Any]:
    with lock():
        meta, path = _load(space_dir, layer, owner_user_id, name)
        _check_expected(meta, expected_updated)
        item = version_entry(meta, int(version))
        if item is None:
            raise ApiError("skill_not_found", f"版本不存在：{name} v{version}")
        if item.get("status") != "in_review":
            raise ApiError("conflict", "只有待审核版本可以发布")
        content_path = version_path(space_dir, layer, owner_user_id, name, int(version))
        try:
            with open(content_path, "r", encoding="utf-8") as handle:
                current_hash = _hash(handle.read())
        except OSError as error:
            raise ApiError("skill_corrupted", f"版本文件缺失：{name} v{version}") from error
        if str(item.get("hash") or "") != current_hash:
            item["status"] = "draft"
            item["updatedAt"] = now_iso()
            meta["updatedAt"] = now_iso()
            write_meta(path, meta)
            raise ApiError("skill_corrupted", "发布校验失败：文件已被修改，已退回草稿")
        previous = published_version(meta)
        if previous is not None and int(previous["version"]) != int(version):
            previous["status"] = "archived"
            previous["archivedAt"] = now_iso()
        item["status"] = "published"
        item["publishedAt"] = now_iso()
        item["reviewedBy"] = reviewed_by
        item["reviewNote"] = note
        item["updatedAt"] = now_iso()
        meta["current"] = int(version)
        meta["updatedAt"] = now_iso()
        write_meta(path, meta)
        return {"ok": True, "meta": meta, "version": int(version)}


def reject_version(space_dir: str, layer: str, owner_user_id: str | None, *,
                   name: str, version: int, reviewed_by: str, reason: str,
                   expected_updated: str | None = None) -> dict[str, Any]:
    with lock():
        meta, path = _load(space_dir, layer, owner_user_id, name)
        _check_expected(meta, expected_updated)
        item = version_entry(meta, int(version))
        if item is None:
            raise ApiError("skill_not_found", f"版本不存在：{name} v{version}")
        if item.get("status") not in ("draft", "in_review"):
            raise ApiError("conflict", "只有草稿/待审核版本可以驳回")
        item["status"] = "rejected"
        item["rejectedAt"] = now_iso()
        item["reviewedBy"] = reviewed_by
        item["reviewNote"] = reason
        item["updatedAt"] = now_iso()
        meta["updatedAt"] = now_iso()
        write_meta(path, meta)
        return {"ok": True, "meta": meta}


def rollback_to(space_dir: str, layer: str, owner_user_id: str | None, *,
                name: str, to_version: int, reviewed_by: str, reason: str = "",
                expected_updated: str | None = None) -> dict[str, Any]:
    with lock():
        meta, path = _load(space_dir, layer, owner_user_id, name)
        _check_expected(meta, expected_updated)
        if open_version(meta) is not None:
            raise ApiError("conflict", "有未结草稿时不能回滚，请先驳回或发布")
        target = version_entry(meta, int(to_version))
        if target is None or target.get("status") not in ("published", "archived"):
            raise ApiError("conflict", "只能回滚到已发布/已归档版本")
        current = published_version(meta)
        if current is not None and int(current["version"]) == int(to_version):
            raise ApiError("conflict", "目标版本就是当前发布版本")
        target_path = version_path(space_dir, layer, owner_user_id, name, int(to_version))
        try:
            with open(target_path, "r", encoding="utf-8") as handle:
                content = handle.read()
        except OSError as error:
            raise ApiError("skill_corrupted", "目标版本文件缺失，无法回滚") from error
        if str(target.get("hash") or "") != _hash(content):
            raise ApiError("skill_corrupted", "目标版本文件校验失败，拒绝回滚")
        version = max_version(meta) + 1
        content_hash = _write_version(space_dir, layer, owner_user_id, name, version, content)
        if current is not None:
            current["status"] = "archived"
            current["archivedAt"] = now_iso()
        entry = _entry(
            version=version, status="published", content_hash=content_hash,
            confidence=target.get("confidence"),
            evidence=[dict(row) for row in target.get("evidence") or []],
            rules_version=str(target.get("rulesVersion") or ""),
            model=str(target.get("model") or ""),
            prompt_version=str(target.get("promptVersion") or ""),
            base_version=int(current["version"]) if current else None,
            rollback_of=int(to_version))
        entry["publishedAt"] = now_iso()
        entry["reviewedBy"] = reviewed_by
        entry["reviewNote"] = reason
        meta["versions"].append(entry)
        meta["current"] = version
        meta["updatedAt"] = now_iso()
        write_meta(path, meta)
        return {"ok": True, "meta": meta, "version": version}


def archive_current(space_dir: str, layer: str, owner_user_id: str | None, *,
                    name: str, reviewed_by: str, reason: str,
                    expected_updated: str | None = None) -> dict[str, Any]:
    with lock():
        meta, path = _load(space_dir, layer, owner_user_id, name)
        _check_expected(meta, expected_updated)
        current = published_version(meta)
        if current is None:
            raise ApiError("conflict", "技能没有已发布版本可归档")
        current["status"] = "archived"
        current["archivedAt"] = now_iso()
        current["reviewedBy"] = reviewed_by
        current["reviewNote"] = reason
        current["updatedAt"] = now_iso()
        meta["current"] = 0
        meta["updatedAt"] = now_iso()
        write_meta(path, meta)
        return {"ok": True, "meta": meta}
