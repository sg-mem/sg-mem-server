"""front-matter 解析与序列化、URI 片段与时间工具。"""

from __future__ import annotations

import datetime
import hashlib
import json
import re
from typing import Any


_FRONT_KEY = re.compile(r"^([A-Za-z][A-Za-z0-9_-]*):\s*(.*)$")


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


def _first_heading(body: str) -> str:
    match = re.search(r"^#\s+(.+)$", body or "", re.MULTILINE)
    return match.group(1).strip() if match else ""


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
