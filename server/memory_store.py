"""记忆库存储：Markdown 条目 + 总览 + 决策记录。

一个**空间**的目录分两层（详见 ``AiWork/记忆空间-单空间目录规划.md``）::

    <space>/
      README.md  AGENTS.md  RESOURCE_POLICY.md  rules/
      user/<user_id>/                  # self 层
        MEMORY.md
        memories/{preferences,entities,events,experiences}/
        resources/{notes,inbox,...}/
        decisions/
        captures/
        skills/
      public/                          # space 层
        MEMORY.md
        memories/{preferences,entities,events,experiences}/
        resources/{notes,inbox,...}/
        decisions/
        skills/

URI 一律相对空间根：``user/<uid>/memories/...``、``public/resources/notes/...``。
一条记忆 = 一个带 front-matter 的 Markdown 文件；写入串行（``_LOCK``），落盘走临时文件 + ``os.replace``。
"""

from __future__ import annotations

import datetime
import hashlib
import json
import os
import re
import shutil
import threading
from typing import Any

import scope as scope_utils

LAYER_SELF = "self"
LAYER_SPACE = "space"

# 记忆类型 → 馆内子目录（相对某个 library 根）。
TYPE_DIRS = {
    "preference": "memories/preferences",
    "entity": "memories/entities",
    "event": "memories/events",
    "experience": "memories/experiences",
    "note": "resources/notes",
    "resource": "resources/notes",
    "wiki": "resources/wiki",
    "decision": "decisions",
}

SCAN_SUBDIRS = [
    "memories/preferences",
    "memories/entities",
    "memories/events",
    "memories/experiences",
    "resources",
    "decisions",
]

WRITABLE_TYPES = ["preference", "entity", "event", "experience", "note", "resource", "wiki"]
MEMORY_TYPES = [*WRITABLE_TYPES, "decision"]
# 未发布的蒸馏产物：默认不进 list/search/overview，只有 owner/admin 审批时可看。
UNPUBLISHED_STATUS = ("draft", "pending", "rejected")

MEMORY_MD_HEADER = """# 记忆库 MEMORY

> 长期事实、偏好、事件、经验与决策都落在本库；正文按类型分目录，`MEMORY.md` 只是总览。
> 想找东西：让 Agent 调 `memory_search` / `memory_list`，或直接打开对应目录。

"""

SPACE_AGENTS_MD = """# 空间作业规范

你在一个 sg-mem **记忆空间**里。空间内分两层：

- `user/<user_id>/`：成员个人层（self），个人记忆/资料/决策/捕获；
- `public/`：空间共享层，团队共享记忆、资料、决策与蒸馏产物。

规则：

- 只写自己的 `user/<自己>/` 与 `public/`；不改他人个人层（owner/admin 代删除外）。
- 公共区以蒸馏出的经验/文档为主，不是个人记忆的垃圾桶。
- 经验与文档的结构见 `rules/experience.md`、`rules/wiki.md`。
"""

SPACE_README_MD = """# 空间说明

这里是 sg-mem 记忆空间的内容根。建议写清：

- 这个空间用来做什么、边界是什么；
- 目录约定（个人层 `user/<uid>/`、共享层 `public/`）；
- 与团队/项目相关的长期约定。

成员与权限以运行数据库为准，不要写在本文件里；密钥、口令一律不要写入。
"""

RESOURCE_POLICY_MD = """# 资料归档规范（可选）

- 个人资料放 `user/<uid>/resources/`；
- 明确要共享的资料放 `public/resources/`；
- 未分类先放 `resources/inbox/`，整理后再归档到 `notes/`、`docs/`、`repos/` 等；
- 长文档/知识页放 `public/resources/wiki/`，短经验放 `public/memories/experiences/`。
"""

RULES_README_MD = """# 空间规则

本目录是空间的规则与模板，由 owner/admin 维护；蒸馏与共享都以这里为准。

- `experience.md`：短经验模板（Situation / Approach / Reflect）；
- `wiki.md`：长文档模板；
- `distill.md`：经验与文档的边界、来源要求、审批与自动发布。

规则优先级：`rules/` > `RESOURCE_POLICY.md` > 服务内置默认。
"""

RULES_EXPERIENCE_MD = """# 经验条目模板（短经验）

经验 = 1–3 屏能读完、可直接照做的结论。必须包含且只包含以下三段：

## Situation

触发条件：什么场景/什么信号下应该想起这条经验。

## Approach

做法：IF / THEN / ELSE 的短句，最多 8 条。

## Reflect

反思：禁止项、边界、踩过的坑。

写作要求：短句、可执行；不要贴大段代码或聊天记录；超过 1–3 屏请改写为 wiki 文档。
"""

RULES_WIKI_MD = """# Wiki 文档模板（长文档）

长文档用于需要完整背景、流程、示例的知识页。必须包含：

## 目的

这篇文档解决什么问题、给谁看。

## 范围与前提

适用/不适用范围、依赖、前置条件。

## 正文

按小节展开；可多级标题。

## 来源

列出蒸馏/写作依据的记忆 URI 或资料。

## 变更记录

- YYYY-MM-DD：变更内容与原因。
"""

RULES_DISTILL_MD = """# 蒸馏规则

- 输入：全体成员的 `user/<uid>/` 记忆 + `public/` 现有内容。
- 边界：短经验写 `public/memories/experiences/`，长文档写 `public/resources/wiki/`。
- 必须带 `sources`（原记忆 URI）与 `derived: true`；缺来源拒绝写入。
- 产物状态：draft → pending → published / rejected。
- 审批：owner/admin；writer 可发起，但不能批准自己的产物。
- 自动发布：`distill.autoPublishHours`（0=不自动）从 pending 起算；驳回优先，不自动发布。
- 规则本身变更需 owner/admin，并记 `rulesVersion`（文件 sha256）。
"""

STATE_GITIGNORE = "*\n!.gitignore\n"

# 写操作串行锁：读改写与总览重建不能交叉。
_LOCK = threading.RLock()

_FRONT_KEY = re.compile(r"^([A-Za-z][A-Za-z0-9_-]*):\s*(.*)$")

# 复制/蒸馏产物允许写入 front-matter 的扩展字段。
EXTRA_META_KEYS = (
    "copiedFrom", "sharedBy", "sharedBy", "sharedAt", "originUpdated",
    "derived", "sources", "distilledAt", "model", "confidence",
    "reviewStatus", "reviewedBy", "reviewedAt", "autoPublished", "publishedAt",
    "rulesVersion", "rejectedReason", "layer",
    "server", "pwd", "projectId",
)


def iso_time(value: datetime.datetime | None = None) -> str:
    now = value or datetime.datetime.now().astimezone()
    return now.isoformat(timespec="seconds")


def short_date(iso: str) -> str:
    return str(iso or "")[:10]


def slug_id(title: str, now: datetime.datetime | None = None) -> str:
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


# ---------------------------------------------------------------------------
# 目录
# ---------------------------------------------------------------------------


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


def _atomic_write(path: str, text: str) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = f"{path}.tmp"
    with open(tmp, "w", encoding="utf-8") as handle:
        handle.write(text)
    os.replace(tmp, path)


def _ensure_library(base: str) -> list[str]:
    created: list[str] = []
    for sub in ["memories/preferences", "memories/entities", "memories/events",
                "memories/experiences", "resources/notes", "resources/inbox",
                "decisions"]:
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


# ---------------------------------------------------------------------------
# URI
# ---------------------------------------------------------------------------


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


# ---------------------------------------------------------------------------
# 读写
# ---------------------------------------------------------------------------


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


def _first_heading(body: str) -> str:
    match = re.search(r"^#\s+(.+)$", body or "", re.MULTILINE)
    return match.group(1).strip() if match else ""


def parse_frontmatter(text: str) -> tuple[dict[str, Any], str]:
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


# ---------------------------------------------------------------------------
# 共享（复制到 public）
# ---------------------------------------------------------------------------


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


# ---------------------------------------------------------------------------
# 蒸馏产物审批
# ---------------------------------------------------------------------------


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
