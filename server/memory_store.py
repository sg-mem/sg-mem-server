"""记忆库存储：Markdown 条目 + 总览 + 决策记录。

布局（与插件侧文档一致，对齐 OpenViking 的分类思路）::

    <data_dir>/
      MEMORY.md                 总览（本模块按扫描结果重建）
      AGENTS.md                 记忆员规范（首次启动写入，之后人可改）
      memories/preferences/     偏好
      memories/entities/        实体事实
      memories/events/          事件与进展
      memories/experiences/     经验教训
      resources/                工作产出与资料
      decisions/                决策记录（插件通过 /api/decisions 写）
      .state/                   vectors.json / 旧 INDEX 归档 / service.json

一条记忆 = 一个带 front-matter 的 Markdown 文件::

    ---
    id: 2026-12-10-foo
    type: preference
    title: "标题"
    tags: ["a", "b"]
    created: 2026-12-10T21:00:00+08:00
    updated: 2026-12-10T21:00:00+08:00
    source: "..."
    confidence: 0.9
    ---

    # 标题

    正文……

只有本进程写库：写操作串行（``_LOCK``），落盘走临时文件 + ``os.replace``。
"""

from __future__ import annotations

import datetime
import hashlib
import json
import os
import re
import threading
from typing import Any

# 记忆类型 → 目录（相对库根）。
TYPE_DIRS = {
    "preference": "memories/preferences",
    "entity": "memories/entities",
    "event": "memories/events",
    "experience": "memories/experiences",
    "note": "resources",
    "resource": "resources",
    "decision": "decisions",
}

WRITABLE_TYPES = ["preference", "entity", "event", "experience", "note", "resource"]
MEMORY_TYPES = [*WRITABLE_TYPES, "decision"]

MEMORY_MD_HEADER = """# 记忆库 MEMORY

> 长期事实、偏好、事件、经验与决策都落在本库；正文按类型分目录，`MEMORY.md` 只是总览。
> 想找东西：让 Agent 调 `memory_search` / `memory_list`，或直接打开对应目录。

"""

AGENTS_MD = """# 记忆库 · 记忆员 / 决策员作业规范

你在**记忆库**会话里。这里的记忆既是资料也是证据：提问的 Agent 在另一条会话里等结论，
你只能通过 `decision_answer` 把结论交回去；记忆由插件落盘，**不要自己写任何文件**。

## 决策流程

1. 先查记忆：读 `MEMORY.md`，再用 `memory_search` 按问题里的关键词搜相关条目
   （偏好、实体事实、事件、经验、历史决策）。相关度高的条目优先读原文。
2. 再看问题：`question`、`type`（text / single / multi）、`options`、`context`（已知信息）、
   `constraints`（约束）。`option` 的 `label` 是唯一合法答案。
3. 记忆与本次 `context` 冲突时，**以本次 context 为准**，并在 `rationale` 里说明冲突。
4. 信息不够就明确说缺什么：`status = "need_info"`，把缺的项写进 `missing`。不要为交差猜。
5. 分析完**必须**调用 `decision_answer`（status = "decided"），一次问题只有一次交付机会。

## 结论质量标准

- `selected` 必须逐字等于 `options` 里的 `label`（single 恰好 1 个，multi ≥ 1 个）。
- `rationale` 写清楚取舍：用了哪些记忆、哪些是推测、为什么放弃其它选项。
- `rejected` 逐项给出被否选项的真实理由，不要写「不合适」这种空话。
- `confidence` 取 0–1，表示结论经得起复核的程度。
- 用户可能在侧边栏插话；插话给出明确决定时**以用户为准**，并在 `rationale` 里注明。

## 边界

- 不要调用 `decision_ask`（记忆库会话里它不可见，递归提问会被挡住）。
- 不要自己创建 / 修改 `decisions/`、`memories/`、`MEMORY.md`：记忆与记录由插件按工具调用落盘。
- 不要反问用户（记忆库会话的打开者可能不在）；缺料走 `need_info`。
"""

STATE_GITIGNORE = "*\n!.gitignore\n"

# 写操作串行锁：读改写与总览重建不能交叉。
_LOCK = threading.RLock()

_FRONT_KEY = re.compile(r"^([A-Za-z][A-Za-z0-9_-]*):\s*(.*)$")


def iso_time(value: datetime.datetime | None = None) -> str:
    """本地 ISO 时间串（带时区偏移）。"""
    now = value or datetime.datetime.now().astimezone()
    return now.isoformat(timespec="seconds")


def short_date(iso: str) -> str:
    """短日期 YYYY-MM-DD。"""
    return str(iso or "")[:10]


def slug_id(title: str, now: datetime.datetime | None = None) -> str:
    """生成记忆 id：YYYY-MM-DD-<ascii slug>，中文标题退化成 q+sha1 前 6 位。"""
    now = now or datetime.datetime.now().astimezone()
    date = now.strftime("%Y-%m-%d")
    ascii_words = re.sub(r"[^a-z0-9\s-]", " ", str(title or "").lower()).strip()
    tail = "-".join(ascii_words.split()[:6])[:48].strip("-")
    if not tail:
        digest = hashlib.sha1(str(title or "").encode("utf-8")).hexdigest()[:6]
        tail = f"q{digest}"
    return f"{date}-{tail}"


def safe_id(value: str) -> str | None:
    text = str(value or "").strip()
    return text if re.fullmatch(r"[A-Za-z0-9._-]+", text) else None


def resolve_uri(data_dir: str, uri: str) -> str | None:
    """把 uri 解析成库内绝对路径；拒绝越界、绝对路径、非 .md。"""
    text = str(uri or "").strip().replace("\\", "/")
    if not text or text.startswith("/") or "\x00" in text:
        return None
    cleaned = os.path.normpath(text)
    if cleaned.startswith("..") or ".." in cleaned.split("/"):
        return None
    if not cleaned.endswith(".md"):
        return None
    root = os.path.normpath(data_dir)
    full = os.path.normpath(os.path.join(root, cleaned))
    if full != root and not full.startswith(root + os.sep):
        return None
    return full


def to_uri(data_dir: str, path: str) -> str | None:
    try:
        rel = os.path.relpath(path, data_dir)
    except ValueError:
        return None
    if rel == "." or rel.startswith(".."):
        return None
    return rel.replace(os.sep, "/")


def ensure_layout(data_dir: str) -> dict[str, Any]:
    """只补缺：目录、AGENTS.md、.state/.gitignore；旧 INDEX.md 归档；总览缺失则重建。"""
    for sub in [
        "memories/preferences",
        "memories/entities",
        "memories/events",
        "memories/experiences",
        "resources",
        "decisions",
        ".state",
    ]:
        os.makedirs(os.path.join(data_dir, *sub.split("/")), exist_ok=True)

    created: list[str] = []
    for name, content in (("AGENTS.md", AGENTS_MD), (".state/.gitignore", STATE_GITIGNORE)):
        path = os.path.join(data_dir, *name.split("/"))
        if os.path.exists(path):
            continue
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(content)
        created.append(name)

    index_file = os.path.join(data_dir, "INDEX.md")
    if os.path.exists(index_file):
        os.replace(index_file, os.path.join(data_dir, ".state", "legacy-INDEX.md"))

    if not os.path.exists(os.path.join(data_dir, "MEMORY.md")):
        render_overview(data_dir)
    return {"data_dir": data_dir, "created": created}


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


def scan_entries(data_dir: str) -> list[dict[str, Any]]:
    """扫描全库条目（记忆 + 资源 + 决策），按 updated 倒序。"""
    entries: list[dict[str, Any]] = []
    for sub in ["memories/preferences", "memories/entities", "memories/events",
                "memories/experiences", "resources", "decisions"]:
        directory = os.path.join(data_dir, *sub.split("/"))
        for path in _list_markdown(directory):
            uri = to_uri(data_dir, path)
            if uri is None:
                continue
            entry = _read_entry_file(data_dir, path, uri)
            if entry is not None:
                entries.append(entry)
    entries.sort(key=lambda item: item["updatedAt"], reverse=True)
    return entries


def _read_entry_file(data_dir: str, path: str, uri: str) -> dict[str, Any] | None:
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
        "body": body,
        "size": info.st_size,
    }


def _normalize_type(entry_type: Any, uri: str) -> str | None:
    if isinstance(entry_type, str) and entry_type in MEMORY_TYPES:
        return entry_type
    sub = "/".join(uri.split("/")[:-1])
    for name, directory in TYPE_DIRS.items():
        if directory == sub:
            return name
    if uri.startswith("resources/"):
        return "note"
    return None


def _first_heading(body: str) -> str:
    match = re.search(r"^#\s+(.+)$", body or "", re.MULTILINE)
    return match.group(1).strip() if match else ""


def parse_frontmatter(text: str) -> tuple[dict[str, Any], str]:
    """解析 front-matter（容忍人工手写的未加引号 YAML 标量）。"""
    source = str(text or "")
    if not source.startswith("---\n"):
        return {}, source
    end = source.find("\n---\n", 4)
    if end == -1:
        return {}, source
    meta_text = source[4:end]
    body = source[end + 5:]
    meta: dict[str, Any] = {}
    for line in meta_text.split("\n"):
        match = _FRONT_KEY.match(line)
        if not match:
            continue
        meta[match.group(1)] = _parse_scalar(match.group(2))
    return meta, body


def _parse_scalar(raw: str) -> Any:
    text = str(raw or "").strip()
    if text == "":
        return ""
    try:
        value = json.loads(text)
        if isinstance(value, (dict, list, str, int, float, bool)) or value is None:
            return value
    except json.JSONDecodeError:
        pass
    if text.startswith("[") and text.endswith("]"):
        inner = text[1:-1].strip()
        if inner == "":
            return []
        return [item.strip().strip("\"'") for item in inner.split(",") if item.strip()]
    return text.strip("\"'")


def render_frontmatter(meta: dict[str, Any], body: str) -> str:
    fields: list[str] = []
    for key, value in meta.items():
        if value is None:
            continue
        if isinstance(value, list):
            fields.append(f"{key}: [{', '.join(json.dumps(str(item), ensure_ascii=False) for item in value)}]")
        elif isinstance(value, bool):
            fields.append(f"{key}: {'true' if value else 'false'}")
        elif isinstance(value, (int, float)):
            fields.append(f"{key}: {value}")
        else:
            fields.append(f"{key}: {json.dumps(str(value), ensure_ascii=False)}")
    head = "---\n" + "\n".join(fields) + "\n---\n"
    return head + ("\n" if body == "" else f"\n{body}")


def _atomic_write(path: str, text: str) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = f"{path}.tmp"
    with open(tmp, "w", encoding="utf-8") as handle:
        handle.write(text)
    os.replace(tmp, path)


def write_entry(data_dir: str, payload: dict[str, Any]) -> dict[str, Any]:
    """新建或覆盖一条记忆。返回工具友好的 dict。"""
    entry_type = str(payload.get("type") or "note")
    if entry_type not in WRITABLE_TYPES:
        return {"ok": False, "message": f"type 只接受 {' / '.join(WRITABLE_TYPES)}（decision 由插件写，不用 memory_write）。"}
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

    sub = TYPE_DIRS[entry_type]
    path = os.path.join(data_dir, *sub.split("/"), f"{entry_id}.md")
    existing = read_entry(data_dir, to_uri(data_dir, path) or "") if os.path.exists(path) else None
    if existing is not None and payload.get("overwrite") is not True:
        return {
            "ok": False,
            "uri": to_uri(data_dir, path),
            "message": f"同名记忆已存在（{to_uri(data_dir, path)}）；要更新就在参数里加 overwrite: true，或用 memory_edit 局部修改。",
        }

    created = existing["created"] if existing is not None else iso_time(now)
    meta = {"id": entry_id, "type": entry_type, "title": title, "tags": tags,
            "created": created, "updated": iso_time(now)}
    if source is not None:
        meta["source"] = source
    if confidence is not None:
        meta["confidence"] = confidence
    if links:
        meta["links"] = links
    body = "" if content == "" else (content if content.startswith("#") else f"# {title}\n\n{content}")
    with _LOCK:
        _atomic_write(path, render_frontmatter(meta, body))
        render_overview(data_dir)
    return {
        "ok": True,
        "uri": to_uri(data_dir, path),
        "path": path,
        "created": existing is None,
        "overwritten": existing is not None,
    }


def read_entry(data_dir: str, uri: str) -> dict[str, Any] | None:
    path = resolve_uri(data_dir, uri)
    if path is None:
        return None
    if not os.path.exists(path):
        return None
    return _read_entry_file(data_dir, path, to_uri(data_dir, path) or "")


def edit_entry(data_dir: str, payload: dict[str, Any]) -> dict[str, Any]:
    """精确字符串替换。"""
    uri = str(payload.get("uri") or "")
    path = resolve_uri(data_dir, uri)
    if path is None:
        return {"ok": False, "message": f"不是记忆库内合法的 .md 路径：{uri}"}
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
    if payload.get("replaceAll") is True:
        next_text = raw.replace(old, new)
    else:
        next_text = raw.replace(old, new, 1)
    next_text = _bump_updated(next_text, iso_time())
    with _LOCK:
        _atomic_write(path, next_text)
        render_overview(data_dir)
    return {"ok": True, "uri": uri, "replacements": count if payload.get("replaceAll") is True else 1}


def forget_entry(data_dir: str, payload: dict[str, Any]) -> dict[str, Any]:
    """删除一条记忆（需要 confirm: true）；决策记录不允许删。"""
    uri = str(payload.get("uri") or "")
    path = resolve_uri(data_dir, uri)
    if path is None:
        return {"ok": False, "message": f"不是记忆库内合法的 .md 路径：{uri}"}
    if not os.path.exists(path):
        return {"ok": False, "message": f"记忆不存在：{uri}"}
    entry = _read_entry_file(data_dir, path, to_uri(data_dir, path) or "")
    if entry is not None and entry["type"] == "decision":
        return {"ok": False, "message": "决策记录不通过 memory_forget 删除（它是审计证据）；确实要删请人手动处理。"}
    with _LOCK:
        os.remove(path)
        render_overview(data_dir)
    return {"ok": True, "uri": uri}


def list_entries(data_dir: str, payload: dict[str, Any]) -> dict[str, Any]:
    """列出条目（不含正文），带类型统计。"""
    entries = scan_entries(data_dir)
    entry_type = payload.get("type")
    if isinstance(entry_type, str) and entry_type != "":
        entries = [entry for entry in entries if entry["type"] == entry_type]
    limit = payload.get("limit")
    limit = min(100, max(1, int(limit))) if isinstance(limit, (int, float)) else 20
    offset = payload.get("offset")
    offset = max(0, int(offset)) if isinstance(offset, (int, float)) else 0
    counts: dict[str, int] = {}
    for entry in scan_entries(data_dir):
        counts[entry["type"]] = counts.get(entry["type"], 0) + 1
    items = [
        {"uri": entry["uri"], "type": entry["type"], "title": entry["title"],
         "tags": entry["tags"], "created": entry["created"], "updated": entry["updated"]}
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


def render_overview(data_dir: str) -> dict[str, Any]:
    """按扫描结果重建 MEMORY.md（调用方已持有 _LOCK 的可重入）。"""
    entries = scan_entries(data_dir)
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

    path = os.path.join(data_dir, "MEMORY.md")
    _atomic_write(path, "\n".join(lines))
    return {"ok": True, "path": path, "entries": len(memories), "decisions": len(decisions)}


def render_memory_line(entry: dict[str, Any]) -> str:
    tags = "" if not entry["tags"] else f" · #{' #'.join(entry['tags'])}"
    return f"- {short_date(entry['created'])} · [{entry['title']}]({entry['uri']}) · {entry['type']}{tags}"


def render_decision_line(entry: dict[str, Any]) -> str:
    answer = " + ".join(entry.get("selected") or entry.get("answer") or []) or "（文本结论）"
    confidence = f"，置信度 {entry['confidence']}" if isinstance(entry.get("confidence"), float) else ""
    return f"- {short_date(entry['created'])} · [{entry['title']}]({entry['uri']}) → {answer}{confidence}"


def _bump_updated(raw: str, updated: str) -> str:
    if not raw.startswith("---\n"):
        return raw
    end = raw.find("\n---\n", 4)
    if end == -1:
        return raw
    head = raw[:end]
    match = re.search(r"^updated:\s*(.*)$", head, re.MULTILINE)
    if match:
        return head[:match.start()] + f"updated: {json.dumps(updated, ensure_ascii=False)}" + head[match.end():] + raw[end:]
    return head + f"\nupdated: {json.dumps(updated, ensure_ascii=False)}" + raw[end:]


def write_decision(data_dir: str, record: dict[str, Any]) -> dict[str, Any]:
    """写一条决策记录（插件通过 /api/decisions 调用）。"""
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
    }
    if source is not None:
        meta["source"] = source
    if confidence is not None:
        meta["confidence"] = confidence
    if record.get("callerCwd") is not None:
        meta["callerCwd"] = str(record["callerCwd"])

    body_lines = [f"# {question}", ""]
    body_lines.extend(["## 结论", ""])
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

    path = os.path.join(data_dir, "decisions", f"{decision_id}.md")
    with _LOCK:
        _atomic_write(path, render_frontmatter(meta, "\n".join(body_lines)))
        render_overview(data_dir)
    return {"ok": True, "id": decision_id, "uri": to_uri(data_dir, path), "path": path}
