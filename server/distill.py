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

import llm
import memory_store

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


def build_prompt(text: str, source: str | None) -> list[dict[str, str]]:
    """构造蒸馏消息。"""
    body = str(text or "").strip()
    if len(body) > MAX_TEXT:
        body = body[:MAX_TEXT] + "\n…（已截断）"
    hint = f"\n来源：{source}" if source else ""
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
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


def distill(text: str, config: dict, source: str | None = None, max_entries: int = MAX_ENTRIES) -> dict:
    """蒸馏并落盘，返回 `{ok, drafted, written, dropped, note?}`。"""
    ready, reason = llm.llm_ready(config)
    if not ready:
        return {"ok": False, "drafted": [], "written": [], "dropped": [], "note": reason}
    if str(text or "").strip() == "":
        return {"ok": False, "drafted": [], "written": [], "dropped": [], "note": "原文为空"}

    output = llm.chat(config, build_prompt(text, source))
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

    written = []
    for entry in drafted:
        result = memory_store.write_entry(config["data_dir"], {
            **entry,
            "source": source or "distill",
            "overwrite": False,
        })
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
