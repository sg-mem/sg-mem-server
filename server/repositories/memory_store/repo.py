"""条目写入、编辑、删除、决策、分享与统计。"""

from __future__ import annotations

import datetime
import os
import shutil
import threading
from typing import Any

from server.domain import scope as scope_utils

from .files import _atomic_write, _list_markdown
from .markdown import _bump_updated, iso_time, parse_frontmatter, render_frontmatter, safe_id, slug_id
from .overview import _render_library_overview
from .paths import library_dir, library_for_uri, parse_uri, public_dir
from .read import _read_entry_file, read_entry, scan_entries
from .types import EXTRA_META_KEYS, LAYER_SELF, LAYER_SPACE, SCAN_SUBDIRS, TYPE_DIRS, UNPUBLISHED_STATUS, WRITABLE_TYPES


_LOCK = threading.RLock()


def _extra_meta(payload: dict[str, Any]) -> dict[str, Any]:
    extra: dict[str, Any] = {}
    for key in EXTRA_META_KEYS:
        if key in payload and payload[key] is not None:
            extra[key] = payload[key]
    return extra


def write_entry(space_root: str, payload: dict[str, Any], *,
                layer: str = LAYER_SELF, author: str, author_name: str | None = None) -> dict[str, Any]:
    entry_type = str(payload.get("type") or "note")
    if entry_type not in WRITABLE_TYPES:
        return {"ok": False, "message": f"type 只接受 {' / '.join(WRITABLE_TYPES)}（decision 由 decision/solve 写）。"}
    title = str(payload.get("title") or "").strip()
    if title == "":
        return {"ok": False, "message": "title 不能为空。"}
    content = str(payload.get("content") or "").replace("\r\n", "\n").strip()
    tags = [str(tag).strip() for tag in payload.get("tags") or [] if str(tag).strip()] if isinstance(payload.get("tags"), list) else []
    links = [str(link).strip() for link in payload.get("links") or [] if str(link).strip()] if isinstance(payload.get("links"), list) else []
    source = payload.get("source")
    source = str(source).strip() if source is not None else None
    confidence = payload.get("confidence")
    confidence = float(confidence) if isinstance(confidence, (int, float)) else None
    now = datetime.datetime.now().astimezone()

    raw_id = str(payload.get("id") or "").strip()
    entry_id = slug_id(title, now) if raw_id == "" else safe_id(raw_id)
    if entry_id is None:
        return {"ok": False, "message": "id 只能包含字母、数字、点、下划线、连字符。"}

    base, prefix = library_dir(space_root, layer, author)
    sub = TYPE_DIRS[entry_type]
    path = os.path.join(base, *sub.split("/"), f"{entry_id}.md")
    uri = f"{prefix}/{sub}/{entry_id}.md"
    existing = read_entry(space_root, uri) if os.path.exists(path) else None
    if existing is not None and payload.get("overwrite") is not True:
        return {
            "ok": False,
            "uri": uri,
            "message": f"同名记忆已存在（{uri}）；要更新就在参数里加 overwrite: true，或用 memory_edit 局部修改。",
        }

    created = existing["created"] if existing is not None else iso_time(now)
    meta = {"id": entry_id, "type": entry_type, "title": title, "tags": tags,
            "created": created, "updated": iso_time(now),
            "layer": layer, "author": author}
    if author_name:
        meta["authorName"] = author_name
    if source is not None:
        meta["source"] = source
    if confidence is not None:
        meta["confidence"] = confidence
    if links:
        meta["links"] = links
    extra = _extra_meta(payload)
    scope_info = scope_utils.from_payload(payload)
    if scope_info["projectId"] and "projectId" not in extra:
        extra["projectId"] = scope_info["projectId"]
    if "server" in extra:
        extra["server"] = scope_utils.normalize_server(extra["server"])
    if "pwd" in extra:
        extra["pwd"] = scope_utils.canonical_pwd(extra["pwd"])
    if "projectId" in extra:
        extra["projectId"] = scope_utils.normalize_project(extra["projectId"])
    meta.update(extra)
    body = "" if content == "" else (content if content.startswith("#") else f"# {title}\n\n{content}")
    with _LOCK:
        _atomic_write(path, render_frontmatter(meta, body))
        _render_library_overview(base)
    return {
        "ok": True,
        "uri": uri,
        "path": path,
        "layer": layer,
        "author": author,
        "created": existing is None,
        "overwritten": existing is not None,
        # 作用域回显：让客户端能显示"这条落在哪个项目"（推导结果必须可见）。
        "projectId": meta.get("projectId"),
        "projectVia": scope_info.get("projectVia"),
    }


def edit_entry(space_root: str, payload: dict[str, Any]) -> dict[str, Any]:
    uri = str(payload.get("uri") or "")
    parsed = parse_uri(space_root, uri)
    if parsed is None:
        return {"ok": False, "message": f"不是空间内合法的 .md 路径：{uri}"}
    path = parsed["path"]
    if not os.path.exists(path):
        return {"ok": False, "message": f"记忆不存在：{uri}"}
    old = payload.get("old")
    new = payload.get("new")
    if not isinstance(old, str) or old == "":
        return {"ok": False, "message": "old 不能为空。"}
    if not isinstance(new, str):
        return {"ok": False, "message": "new 必须是字符串。"}
    with open(path, "r", encoding="utf-8") as handle:
        raw = handle.read()
    count = raw.count(old)
    if count == 0:
        return {"ok": False, "message": f"old 在 {uri} 里没有出现；请先 memory_read 看原文。"}
    if count > 1 and payload.get("replaceAll") is not True:
        return {"ok": False, "message": f"old 在 {uri} 里出现了 {count} 次；确认要全部替换就传 replaceAll: true。"}
    next_text = raw.replace(old, new) if payload.get("replaceAll") is True else raw.replace(old, new, 1)
    next_text = _bump_updated(next_text, iso_time())
    base, _, _ = library_for_uri(space_root, uri)
    with _LOCK:
        _atomic_write(path, next_text)
        _render_library_overview(base)
    return {"ok": True, "uri": uri, "replacements": count if payload.get("replaceAll") is True else 1}


def forget_entry(space_root: str, payload: dict[str, Any]) -> dict[str, Any]:
    uri = str(payload.get("uri") or "")
    parsed = parse_uri(space_root, uri)
    if parsed is None:
        return {"ok": False, "message": f"不是空间内合法的 .md 路径：{uri}"}
    path = parsed["path"]
    if not os.path.exists(path):
        return {"ok": False, "message": f"记忆不存在：{uri}"}
    entry = _read_entry_file(path, uri, layer=parsed["layer"], author=parsed["author"])
    if entry is not None and entry["type"] == "decision":
        return {"ok": False, "message": "决策记录不通过 memory_forget 删除（它是审计证据）；确实要删请人手动处理。"}
    base, _, _ = library_for_uri(space_root, uri)
    with _LOCK:
        os.remove(path)
        _render_library_overview(base)
    return {"ok": True, "uri": uri}


def list_entries(space_root: str, payload: dict[str, Any],
                 libraries: list[dict[str, Any]]) -> dict[str, Any]:
    all_entries = scan_entries(space_root, libraries)
    entry_type = payload.get("type")
    entries = all_entries
    if isinstance(entry_type, str) and entry_type != "":
        entries = [entry for entry in entries if entry["type"] == entry_type]
    layer = payload.get("layer")
    if isinstance(layer, str) and layer in (LAYER_SELF, LAYER_SPACE):
        entries = [entry for entry in entries if entry["layer"] == layer]
    author = payload.get("author")
    if isinstance(author, str) and author:
        entries = [entry for entry in entries if entry["author"] == author]
    limit = payload.get("limit")
    limit = min(100, max(1, int(limit))) if isinstance(limit, (int, float)) else 20
    offset = payload.get("offset")
    offset = max(0, int(offset)) if isinstance(offset, (int, float)) else 0
    counts: dict[str, int] = {}
    for entry in all_entries:
        counts[entry["type"]] = counts.get(entry["type"], 0) + 1
    items = [
        {"uri": entry["uri"], "type": entry["type"], "title": entry["title"],
         "tags": entry["tags"], "created": entry["created"], "updated": entry["updated"],
         "layer": entry["layer"], "author": entry["author"], "authorName": entry["authorName"]}
        for entry in entries[offset:offset + limit]
    ]
    return {
        "ok": True,
        "total": len(entries),
        "offset": offset,
        "entries": items,
        "counts": counts,
        "overview": "MEMORY.md",
    }


def write_decision(space_root: str, record: dict[str, Any], *,
                   layer: str = LAYER_SELF, author: str,
                   author_name: str | None = None) -> dict[str, Any]:
    question = str(record.get("question") or "").strip()
    if question == "":
        return {"ok": False, "message": "question 不能为空。"}
    raw_id = str(record.get("id") or "").strip()
    decision_id = safe_id(raw_id) if raw_id else slug_id(question)
    if decision_id is None:
        return {"ok": False, "message": "id 只能包含字母、数字、点、下划线、连字符。"}
    created = str(record.get("timestamp") or iso_time())
    options = [str(option) for option in record.get("options") or []]
    selected = [str(item) for item in record.get("selected") or []]
    answer = [str(item) for item in record.get("answer") or []]
    rationale = str(record.get("rationale") or "").strip()
    rejected = record.get("rejected") or []
    if isinstance(rejected, dict):
        rejected = [{"label": key, "reason": value} for key, value in rejected.items()]
    missing = [str(item) for item in record.get("missing") or []]
    confidence = record.get("confidence")
    confidence = float(confidence) if isinstance(confidence, (int, float)) else None
    status = str(record.get("status") or "decided")
    source = str(record.get("session") or "") or None

    meta = {
        "id": decision_id,
        "type": "decision",
        "title": question[:80],
        "created": created,
        "updated": created,
        "question": question,
        "options": options,
        "selected": selected,
        "answer": answer,
        "status": status,
        "layer": layer,
        "author": author,
    }
    if author_name:
        meta["authorName"] = author_name
    if source is not None:
        meta["source"] = source
    if confidence is not None:
        meta["confidence"] = confidence
    if record.get("callerCwd") is not None:
        meta["callerCwd"] = str(record["callerCwd"])

    body_lines = [f"# {question}", "", "## 结论", ""]
    if selected:
        body_lines.extend([f"- {label}" for label in selected])
    elif answer:
        body_lines.extend([f"- {text}" for text in answer])
    else:
        body_lines.append("（无）")
    body_lines.extend(["", "## 理由", "", rationale or "（未提供）", ""])
    if rejected:
        body_lines.extend(["## 被否选项", ""])
        for item in rejected:
            if isinstance(item, dict):
                body_lines.append(f"- `{item.get('label', '')}`：{item.get('reason', '')}")
            else:
                body_lines.append(f"- {item}")
        body_lines.append("")
    if missing:
        body_lines.extend(["## 缺失信息", ""])
        body_lines.extend([f"- {item}" for item in missing])
        body_lines.append("")

    base, prefix = library_dir(space_root, layer, author)
    path = os.path.join(base, "decisions", f"{decision_id}.md")
    uri = f"{prefix}/decisions/{decision_id}.md"
    with _LOCK:
        _atomic_write(path, render_frontmatter(meta, "\n".join(body_lines)))
        _render_library_overview(base)
    return {"ok": True, "id": decision_id, "uri": uri, "path": path}


def share_entry(space_root: str, uri: str, *, shared_by: str,
                shared_by_name: str | None = None) -> dict[str, Any]:
    """把 self 层条目**复制**到 public/；原条目不变。"""
    parsed = parse_uri(space_root, uri)
    if parsed is None or parsed["layer"] != LAYER_SELF:
        return {"ok": False, "message": "只能共享自己的个人层（self）记忆"}
    entry = read_entry(space_root, uri)
    if entry is None:
        return {"ok": False, "message": f"记忆不存在：{uri}"}
    if entry["type"] == "decision":
        return {"ok": False, "message": "决策记录暂不支持共享"}

    sub = TYPE_DIRS.get(entry["type"], "resources/notes")
    public = public_dir(space_root)
    base_id = f"{entry['id']}-shared"
    candidate = base_id
    index = 1
    while os.path.exists(os.path.join(public, *sub.split("/"), f"{candidate}.md")):
        index += 1
        candidate = f"{base_id}-{index}"
    now = iso_time()
    with open(parsed["path"], "r", encoding="utf-8") as handle:
        meta, body = parse_frontmatter(handle.read())
    meta.update({
        "id": candidate,
        "type": entry["type"],
        "title": entry["title"],
        "updated": now,
        "layer": LAYER_SPACE,
        "author": entry["author"],
        "copiedFrom": uri,
        "sharedBy": shared_by,
        "sharedAt": now,
        "originUpdated": entry["updated"],
    })
    if entry["authorName"]:
        meta["authorName"] = entry["authorName"]
    if shared_by_name:
        meta["sharedByName"] = shared_by_name
    path = os.path.join(public, *sub.split("/"), f"{candidate}.md")
    target_uri = f"public/{sub}/{candidate}.md"
    with _LOCK:
        _atomic_write(path, render_frontmatter(meta, body))
        _render_library_overview(public)
    return {"ok": True, "uri": target_uri, "source": uri, "id": candidate}


def space_stats(space_root: str, libraries: list[dict[str, Any]]) -> dict[str, Any]:
    entries = scan_entries(space_root, libraries)
    total_bytes = 0
    for entry in entries:
        total_bytes += int(entry.get("size") or 0)
    per_type: dict[str, int] = {}
    for entry in entries:
        per_type[entry["type"]] = per_type.get(entry["type"], 0) + 1
    latest = entries[0]["updated"] if entries else None
    return {"entries": len(entries), "bytes": total_bytes, "perType": per_type,
            "lastUpdated": latest}


def walk_tree(space_root: str, libraries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """可见文件树：只返回可见 library 下的 md 文件（供后台浏览）。"""
    rows: list[dict[str, Any]] = []
    for library in libraries:
        base = library["base"]
        for sub in SCAN_SUBDIRS:
            directory = os.path.join(base, *sub.split("/"))
            for path in _list_markdown(directory):
                rel = os.path.relpath(path, base).replace(os.sep, "/")
                rows.append({
                    "uri": f"{library['prefix']}/{rel}",
                    "layer": library.get("layer"),
                    "author": library.get("author"),
                    "authorName": library.get("authorName"),
                    "size": os.path.getsize(path),
                    "updatedAt": datetime.datetime.fromtimestamp(os.path.getmtime(path)).astimezone().isoformat(timespec="seconds"),
                })
    rows.sort(key=lambda item: item["updatedAt"], reverse=True)
    return rows


def remove_tree(path: str) -> None:
    if os.path.isdir(path):
        shutil.rmtree(path, ignore_errors=False)


def public_entries(space_root: str, *, include_unpublished: bool = False) -> list[dict[str, Any]]:
    libraries = [{"prefix": "public", "base": public_dir(space_root),
                  "layer": LAYER_SPACE, "author": None}]
    return scan_entries(space_root, libraries, include_unpublished=include_unpublished)


def list_unpublished(space_root: str, status: str | None = None) -> list[dict[str, Any]]:
    entries = public_entries(space_root, include_unpublished=True)
    items = [entry for entry in entries
             if entry.get("reviewStatus") in UNPUBLISHED_STATUS]
    if status:
        items = [entry for entry in items if entry.get("reviewStatus") == status]
    return items


def set_review_status(space_root: str, uri: str, status: str, *,
                      actor: str, actor_name: str | None = None,
                      reason: str | None = None,
                      auto: bool = False) -> dict[str, Any]:
    """把 public 层蒸馏产物从 draft/pending 改为 published/rejected。"""
    if status not in ("draft", "pending", "published", "rejected"):
        raise ValueError("reviewStatus 非法")
    parsed = parse_uri(space_root, uri)
    if parsed is None or parsed["layer"] != LAYER_SPACE:
        raise ValueError("只能审批 public/ 层的蒸馏产物")
    path = parsed["path"]
    if not os.path.isfile(path):
        raise ValueError(f"产物不存在：{uri}")
    with open(path, "r", encoding="utf-8") as handle:
        raw = handle.read()
    meta, body = parse_frontmatter(raw)
    current = str(meta.get("reviewStatus") or "draft")
    if status == "published" and current == "rejected":
        raise ValueError("已驳回的产物不能直接发布；请重新蒸馏")
    now = iso_time()
    meta["reviewStatus"] = status
    meta["reviewedBy"] = actor
    if actor_name:
        meta["reviewedByName"] = actor_name
    meta["reviewedAt"] = now
    if status == "published":
        meta["publishedAt"] = now
        if auto:
            meta["autoPublished"] = True
    if status == "rejected":
        meta["rejectedReason"] = str(reason or "")
    with _LOCK:
        _atomic_write(path, render_frontmatter(meta, body))
        _render_library_overview(public_dir(space_root))
    return {"ok": True, "uri": uri, "reviewStatus": status, "reviewedAt": now}


def auto_publish_due(space_root: str, hours: int) -> list[str]:
    """pending 超过 autoPublishHours 自动发布；0=不自动，rejected 不参与。"""
    if not hours or hours <= 0:
        return []
    import datetime as _dt
    cutoff = _dt.datetime.now().astimezone() - _dt.timedelta(hours=hours)
    published: list[str] = []
    for entry in list_unpublished(space_root, "pending"):
        stamp = entry.get("distilledAt") or entry.get("updated")
        try:
            moment = _dt.datetime.fromisoformat(str(stamp))
        except ValueError:
            continue
        if moment > cutoff:
            continue
        try:
            set_review_status(space_root, entry["uri"], "published",
                              actor="system:auto-publish", auto=True)
            published.append(entry["uri"])
        except ValueError:
            continue
    return published
