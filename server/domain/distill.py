"""把原文（对话 / 笔记）蒸馏成记忆条目。

流程：拼提示词 → 调 OpenAI 兼容 chat → 从输出剥 JSON 数组 → 逐条校验 →
`memory_store.write_entry` 落盘（source 标注来源）。

铁律：
- 模型给的条目全部校验后才写入；非法条目丢弃并在结果里列出，不半途落盘。
- 类型只接受 preference / entity / event / experience / note；decision 不由此写。
- 蒸馏失败不阻断捕获：调用方负责把异常转成 note。
"""

from __future__ import annotations

import re

from server.core.i18n import content_language_rule
from server.integrations import llm
from server.repositories import memory_store
from server.repositories import observability


MAX_ENTRIES = 8
MAX_TEXT = 12000

SYSTEM_PROMPT = """你是记忆库的整理员。从给定原文里抽取**可长期复用**的记忆，输出一个 JSON 数组，不要输出别的文字。

每条记忆：
{"type": "preference|entity|event|experience|note", "title": "一句话标题", "content": "自包含的正文", "tags": ["标签"], "confidence": 0.0-1.0}

规则：
- 只抽事实、决定、偏好、经验、关键事件；寒暄、过程性摸索、重复内容不要。
- title 具体到能被检索命中（含人名/项目/工具/结论），不要“一些想法”。
- content 用完整句子，写清背景、结论与理由，将来脱离原文也能读懂。
- 敏感信息（密钥、口令）不要写。
- 没有值得记的就输出 []。
"""


def build_prompt(text: str, source: str | None, language: str = "auto") -> list[dict[str, str]]:
    """构造蒸馏消息。"""
    body = str(text or "").strip()
    if len(body) > MAX_TEXT:
        body = body[:MAX_TEXT] + "\n…（已截断）"
    hint = f"\n来源：{source}" if source else ""
    return [
        {"role": "system", "content": SYSTEM_PROMPT + content_language_rule(language)},
        {"role": "user", "content": f"原文：\n\n{body}{hint}"},
    ]


def _clean_title(value: object) -> str:
    text = str(value or "").strip()
    return re.sub(r"\s+", " ", text)[:120]


def normalize_entry(item: object) -> dict | None:
    """校验模型给出的一条；非法返回 None。"""
    if not isinstance(item, dict):
        return None
    entry_type = str(item.get("type") or "").strip()
    if entry_type not in memory_store.WRITABLE_TYPES:
        return None
    title = _clean_title(item.get("title"))
    content = str(item.get("content") or "").strip()
    if title == "" or content == "":
        return None
    tags = item.get("tags") if isinstance(item.get("tags"), list) else []
    tags = [str(tag).strip() for tag in tags if str(tag).strip()][:6]
    confidence = item.get("confidence")
    confidence = float(confidence) if isinstance(confidence, (int, float)) and 0 <= confidence <= 1 else None
    return {"type": entry_type, "title": title, "content": content, "tags": tags, "confidence": confidence}


def distill(text: str, config: dict, source: str | None = None, max_entries: int = MAX_ENTRIES,
            language: str = "auto") -> dict:
    """蒸馏并落盘，返回 `{ok, drafted, written, dropped, note?}`。"""
    ready, reason = llm.llm_ready(config)
    if not ready:
        return {"ok": False, "drafted": [], "written": [], "dropped": [], "note": reason}
    if str(text or "").strip() == "":
        return {"ok": False, "drafted": [], "written": [], "dropped": [], "note": "原文为空"}

    with observability.calling("distill"):
        output = llm.chat(config, build_prompt(text, source, language))
    try:
        items = llm.extract_json_array(output)
    except RuntimeError as error:
        return {"ok": False, "drafted": [], "written": [], "dropped": [], "note": str(error)}

    drafted = []
    dropped = []
    for item in items[:max_entries]:
        entry = normalize_entry(item)
        if entry is None:
            dropped.append(item if isinstance(item, dict) else {"raw": str(item)[:200]})
            continue
        drafted.append(entry)

    space_dir = str(config.get("space_dir") or "")
    author = str(config.get("author") or "")
    layer = str(config.get("layer") or "self")
    if not space_dir or not author:
        return {"ok": False, "drafted": drafted, "written": [], "dropped": dropped,
                "note": "缺少空间或作者上下文"}
    written = []
    for entry in drafted:
        result = memory_store.write_entry(space_dir, {
            **entry,
            "source": source or "distill",
            "overwrite": False,
        }, layer=layer, author=author, author_name=config.get("authorName"))
        if result.get("ok"):
            written.append({"uri": result.get("uri"), "title": entry["title"], "type": entry["type"]})
        else:
            dropped.append({"title": entry["title"], "reason": result.get("message")})
    return {
        "ok": len(written) > 0 or not drafted,
        "drafted": drafted,
        "written": written,
        "dropped": dropped,
        "note": None if drafted else "模型没有抽到值得记的内容",
    }


# ---------------------------------------------------------------------------
# 空间蒸馏：全体 self + public → public 经验/wiki 草稿（待审批）
# ---------------------------------------------------------------------------

import hashlib
import os
import secrets

SPACE_SYSTEM_PROMPT = """你是记忆空间的蒸馏员。把全体成员的个人记忆与公共记忆，提炼成可复用的经验或文档。

输出一个 JSON 数组，不要输出其它文字。每条：

{"kind": "experience|wiki", "title": "一句话标题", "content": "Markdown 正文",
 "tags": ["标签"], "sources": ["user/<uid>/memories/... 或 public/..."]}

规则：
- experience：短经验，必须含且只含 `## Situation`、`## Approach`、`## Reflect` 三段，1–3 屏，Approach ≤8 条；
- wiki：长文档，必须含 `## 目的`、`## 范围与前提`、`## 正文`、`## 来源`、`## 变更记录`；
- 每条必须有 sources，且只能引用输入里出现过的 URI；
- 不要复制个人偏好/画像；不要编造事实；没有可提炼的就输出 []。
"""

RULES_REQUIRED = {
    "experience": ["## Situation", "## Approach", "## Reflect"],
    "wiki": ["## 目的", "## 范围与前提", "## 正文", "## 来源", "## 变更记录"],
}

MAX_SPACE_INPUT = 12000


def _rules_version(space_dir: str) -> str:
    digest = hashlib.sha256()
    for name in ("experience", "wiki", "distill"):
        path = os.path.join(space_dir, "rules", f"{name}.md")
        try:
            with open(path, "rb") as handle:
                digest.update(handle.read())
        except OSError:
            continue
    return digest.hexdigest()


def validate_kind_content(kind: str, content: str) -> tuple[bool, str]:
    required = RULES_REQUIRED.get(kind)
    if required is None:
        return False, f"未知产物类型：{kind}"
    normalized = "\n".join(line.strip().lower() for line in str(content or "").splitlines())
    missing = [section for section in required if section.lower() not in normalized]
    if missing:
        return False, f"缺少规则要求的章节：{', '.join(missing)}"
    return True, ""


def gather_space_input(space_dir: str, user_ids: list[str]) -> tuple[str, dict[str, dict]]:
    """收集 ``user_ids`` 个人层 + public（已发布）条目，返回文本与 uri→entry 映射。

    ``user_ids`` 必须由调用方按当前身份/成员表传入，禁止在这里直接 ``os.listdir(user)``
    把已移除成员或不可见成员的个人记忆喂给蒸馏。
    """
    from server.repositories.memory_store import member_dir, public_dir, scan_entries
    libraries = [{"prefix": "public", "base": public_dir(space_dir),
                  "layer": "space", "author": None}]
    seen: set[str] = set()
    for raw in user_ids:
        user_id = str(raw or "").strip()
        if (not user_id or user_id in {".", ".."} or "/" in user_id or "\\" in user_id
                or user_id in seen):
            continue
        seen.add(user_id)
        libraries.append({"prefix": f"user/{user_id}",
                          "base": member_dir(space_dir, user_id),
                          "layer": "self", "author": user_id})
    entries = scan_entries(space_dir, libraries)
    by_uri = {entry["uri"]: entry for entry in entries}
    chunks: list[str] = []
    total = 0
    for entry in entries:
        piece = f"[{entry['uri']}] {entry['title']}\n{str(entry.get('body') or '')[:600]}\n"
        if total + len(piece) > MAX_SPACE_INPUT:
            break
        chunks.append(piece)
        total += len(piece)
    return "\n".join(chunks), by_uri


def distill_space(space_dir: str, config: dict, *, actor: str,
                  actor_name: str | None = None, max_entries: int = 6,
                  language: str = "auto", user_ids: list[str]) -> dict:
    """手动/定时蒸馏：产出 public 草稿（reviewStatus=pending），不直接发布。"""
    ready, reason = llm.llm_ready(config)
    if not ready:
        return {"ok": False, "drafts": [], "dropped": [], "note": reason}
    source_text, by_uri = gather_space_input(space_dir, user_ids)
    if not source_text.strip():
        return {"ok": False, "drafts": [], "dropped": [], "note": "空间里还没有可蒸馏的记忆"}
    with observability.calling("distill", space_dir=space_dir):
        output = llm.chat(config, [
            {"role": "system", "content": SPACE_SYSTEM_PROMPT + content_language_rule(language)},
            {"role": "user", "content": f"输入记忆：\n\n{source_text}"},
        ])
    try:
        items = llm.extract_json_array(output)
    except RuntimeError as error:
        return {"ok": False, "drafts": [], "dropped": [], "note": str(error)}

    rules_version = _rules_version(space_dir)
    drafts: list[dict] = []
    dropped: list[dict] = []
    for item in items[:max_entries]:
        if not isinstance(item, dict):
            dropped.append({"reason": "不是对象", "raw": str(item)[:120]})
            continue
        kind = str(item.get("kind") or "").strip()
        title = str(item.get("title") or "").strip()
        content = str(item.get("content") or "").strip()
        sources = [str(uri) for uri in item.get("sources") or [] if str(uri).strip()]
        if not title or not content:
            dropped.append({"title": title, "reason": "title/content 为空"})
            continue
        valid, problem = validate_kind_content(kind, content)
        if not valid:
            dropped.append({"title": title, "reason": problem})
            continue
        if not sources:
            dropped.append({"title": title, "reason": "缺少 sources"})
            continue
        unknown = [uri for uri in sources if uri not in by_uri]
        if unknown:
            dropped.append({"title": title, "reason": f"sources 不在输入范围：{unknown[:3]}"})
            continue
        tags = [str(tag) for tag in item.get("tags") or []][:6]
        confidence = item.get("confidence")
        confidence = float(confidence) if isinstance(confidence, (int, float)) and 0 <= confidence <= 1 else 0.6
        entry_id = f"{memory_store.slug_id(title)}-d{secrets.token_hex(3)}"
        payload = {
            "type": "wiki" if kind == "wiki" else "experience",
            "id": entry_id,
            "title": title,
            "content": content,
            "tags": tags,
            "confidence": confidence,
            "derived": True,
            "sources": sources,
            "distilledAt": memory_store.iso_time(),
            "model": str(config.get("model") or ""),
            "reviewStatus": "pending",
            "rulesVersion": rules_version,
            "overwrite": False,
        }
        saved = memory_store.write_entry(space_dir, payload, layer="space",
                                         author=actor, author_name=actor_name)
        if not saved.get("ok"):
            dropped.append({"title": title, "reason": saved.get("message")})
            continue
        drafts.append({"uri": saved["uri"], "title": title, "kind": kind,
                       "sources": sources, "rulesVersion": rules_version})
    return {"ok": bool(drafts) or not items, "drafts": drafts, "dropped": dropped,
            "rulesVersion": rules_version,
            "note": None if drafts else "没有产出可发布的草稿"}
