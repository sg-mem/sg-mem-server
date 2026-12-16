"""技能领域规则：命名、正文、证据、质量门与权限。

数据层（``repositories/skill_store``）只做读写；这里放“什么算合法技能”和
“谁能对哪一层做什么”，由 ``services/skills.py`` 调用。
"""

from __future__ import annotations

import re
from typing import Any

from server.core import redact
from server.core.errors import forbidden, invalid_argument
from server.repositories import memory_store

from server.repositories.skill_store.layout import (
    LAYER_SELF,
    LAYER_SPACE,
    normalize_name,
    validate_name,
)


MAX_TITLE = 80
MAX_DESCRIPTION = 300
MAX_TAGS = 8
MAX_TAG = 24
MAX_CONTENT = 12000
SECTIONS = ("何时使用", "步骤", "验证", "注意事项")
REQUIRED_SECTIONS = ("何时使用", "步骤", "注意事项")
PLACEHOLDER_RE = re.compile(r"TODO|TBD|待补充|XXX", re.IGNORECASE)


def _text(value: Any) -> str:
    return str(value or "").strip()


def require_name(name: str) -> str:
    candidate = normalize_name(name)
    if not validate_name(candidate):
        raise invalid_argument("技能名只能是小写字母/数字/连字符，1–64 位，且不能以连字符开头或结尾")
    return candidate


def validate_fields(*, title: Any, description: Any, tags: Any) -> tuple[str, str, list[str]]:
    title_text = _text(title)
    if not title_text:
        raise invalid_argument("title 不能为空")
    if len(title_text) > MAX_TITLE:
        raise invalid_argument(f"title 不能超过 {MAX_TITLE} 字")
    desc_text = _text(description)
    if not desc_text:
        raise invalid_argument("description 不能为空（写清何时使用）")
    if len(desc_text) > MAX_DESCRIPTION:
        raise invalid_argument(f"description 不能超过 {MAX_DESCRIPTION} 字")
    raw_tags = tags if isinstance(tags, list) else []
    cleaned: list[str] = []
    for item in raw_tags:
        tag = _text(item)
        if not tag:
            continue
        if len(tag) > MAX_TAG:
            raise invalid_argument(f"标签不能超过 {MAX_TAG} 字：{tag}")
        if tag not in cleaned:
            cleaned.append(tag)
    if len(cleaned) > MAX_TAGS:
        raise invalid_argument(f"标签最多 {MAX_TAGS} 个")
    return title_text, desc_text, cleaned


def validate_content(content: Any) -> str:
    text = str(content or "").strip()
    if not text:
        raise invalid_argument("正文不能为空")
    if len(text) > MAX_CONTENT:
        raise invalid_argument(f"正文不能超过 {MAX_CONTENT} 字")
    if PLACEHOLDER_RE.search(text):
        raise invalid_argument("正文不能包含 TODO/TBD/待补充 等占位内容")
    if re.search(r"^#\s+", text, re.MULTILINE):
        raise invalid_argument("正文不要写一级标题（导出时会自动生成）")
    headings = re.findall(r"^##\s+(.+)$", text, re.MULTILINE)
    if not headings:
        raise invalid_argument("正文必须包含四段式小节")
    if len(set(headings)) != len(headings):
        raise invalid_argument("正文小节不能重复")
    unknown = [name for name in headings if name.strip() not in SECTIONS]
    if unknown:
        raise invalid_argument(f"正文只允许四段式小节，未知小节：{', '.join(unknown)}")
    for required in REQUIRED_SECTIONS:
        if required not in [name.strip() for name in headings]:
            raise invalid_argument(f"正文缺少小节：## {required}")
    order = [name.strip() for name in headings]
    expected = [name for name in SECTIONS if name in order]
    if order != expected:
        raise invalid_argument("正文小节顺序必须是：何时使用 / 步骤 / 验证 / 注意事项")
    steps_block = _section_body(text, "步骤")
    numbered = re.findall(r"^\s*\d+\.\s+\S+", steps_block, re.MULTILINE)
    if len(numbered) < 2:
        raise invalid_argument("## 步骤 至少写 2 条编号步骤")
    return text


def _section_body(text: str, name: str) -> str:
    match = re.search(rf"^##\s+{re.escape(name)}\s*$", text, re.MULTILINE)
    if not match:
        return ""
    start = match.end()
    following = re.search(r"^##\s+", text[start:], re.MULTILINE)
    end = start + following.start() if following else len(text)
    return text[start:end]


def scrub_content(content: str) -> tuple[str, list[str]]:
    """密钥脱敏；返回（清洗后正文，命中类型）。"""
    return redact.redact(str(content or ""))


def validate_evidence(space_dir: str, layer: str, owner_user_id: str | None,
                      evidence: Any) -> list[dict[str, Any]]:
    if not isinstance(evidence, list) or not evidence:
        raise invalid_argument("evidence 不能为空（至少一条本层证据）")
    expected_prefix = "public/" if layer == LAYER_SPACE else f"user/{owner_user_id}/"
    result: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for row in evidence:
        if isinstance(row, str):
            row = {"uri": row}
        if not isinstance(row, dict):
            continue
        uri = _text(row.get("uri"))
        if not uri.startswith(expected_prefix):
            raise invalid_argument(f"证据必须来自本层（{expected_prefix}…）：{uri or '空'}")
        entry = memory_store.read_entry(space_dir, uri)
        if entry is None:
            raise invalid_argument(f"证据不存在或不可见：{uri}")
        session = _text(row.get("sessionId"))
        key = (uri, session)
        if key in seen:
            continue
        seen.add(key)
        result.append({
            "uri": uri,
            "sessionId": session,
            "summary": _text(row.get("summary"))[:200],
            "at": _text(row.get("at")),
        })
    if not result:
        raise invalid_argument("没有有效证据")
    return result


def validate_confidence(value: Any) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise invalid_argument("confidence 必须是 0–1 的数字")
    number = float(value)
    if number < 0 or number > 1:
        raise invalid_argument("confidence 必须在 0–1 之间")
    return round(number, 3)


def quality_gate(*, layer: str, owner_user_id: str | None, item: dict[str, Any],
                 content: str, cfg: dict[str, Any]) -> dict[str, Any]:
    """提交审核前的门槛；不通过返回缺口，不抛错。"""
    blocked: list[str] = []
    notes: list[str] = []
    evidence = [row for row in item.get("evidence") or [] if isinstance(row, dict)]
    min_evidence = int(cfg.get("minEvidence") or 2)
    if len(evidence) < min_evidence:
        blocked.append(f"证据不足：{len(evidence)}/{min_evidence}")
    sessions = {str(row.get("sessionId")) for row in evidence if row.get("sessionId")}
    min_sessions = int(cfg.get("minDistinctSessions") or 2)
    if sessions and len(sessions) < min_sessions:
        blocked.append(f"有效会话不足：{len(sessions)}/{min_sessions}")
    elif not sessions:
        notes.append("证据没有 sessionId，已跳过会话门槛")
    confidence = item.get("confidence")
    min_confidence = float(cfg.get("minConfidence") if cfg.get("minConfidence") is not None else 0.6)
    if not isinstance(confidence, (int, float)) or float(confidence) < min_confidence:
        blocked.append(f"置信度不足：{confidence}/{min_confidence}")
    try:
        validate_content(content)
    except Exception as error:  # noqa: BLE001 - 缺口统一收集
        blocked.append(f"正文不合规：{error}")
    if layer == LAYER_SELF and not owner_user_id:
        blocked.append("个人技能缺少 ownerUserId")
    return {"ok": not blocked, "blocked": blocked, "notes": notes}


def require_manager(identity: Any, message: str = "需要空间 owner/admin 权限") -> None:
    if not identity.is_manager:
        raise forbidden(message)


def require_can_manage(identity: Any, layer: str, owner_user_id: str | None) -> None:
    """团队层要 owner/admin；个人层要本人。"""
    if layer == LAYER_SPACE:
        require_manager(identity)
        return
    if layer != LAYER_SELF:
        raise invalid_argument("layer 只能是 self 或 space")
    if str(identity.user_id) != str(owner_user_id or ""):
        raise forbidden("个人技能只有本人可以管理")


def require_can_read_self(identity: Any, owner_user_id: str | None,
                          *, allow_manager: bool = False) -> None:
    if str(identity.user_id) == str(owner_user_id or ""):
        return
    if allow_manager and identity.is_manager:
        return
    raise forbidden("无权查看该成员的技能")
