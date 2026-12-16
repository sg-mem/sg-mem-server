"""服务器端记忆 agent：检索 + LLM 推理。

两种用法：

- ``memory_reflect``：先检索记忆库拿证据，再让服务器配置的 LLM 基于证据回答；
  agent 未启用/调用失败时**降级**为纯检索结果（``mode: retrieval``），不报 500。
- ``decide``：服务器端决策 —— 检索相关记忆 + 让 LLM 在给定选项里选一个并给出理由，
  结果写进该用户的决策库。需要 agent 可用（``agent.enabled`` + baseURL/model）。

配置读 ``agent`` 段；缺省字段回退到 ``llm`` 段（同一个服务商可复用）：

```json
{
  "agent": {
    "enabled": true,
    "baseURL": "https://api.example.com/v1",
    "apiKey": "sk-…",
    "model": "deepseek-chat",
    "maxEvidence": 6,
    "timeout": 60
  }
}
```
"""

from __future__ import annotations

import json
import re
from typing import Any

from server.domain import soul
from server.core.i18n import answer_language_rule, content_language_rule
from server.integrations import llm
from server.repositories import memory_store
from server.repositories import observability
from server.repositories import search_store


# 多轮对话：最多回带多少条历史、总字符上限（避免把整段聊天塞进 prompt）。
MAX_HISTORY_TURNS = 12
MAX_HISTORY_CHARS = 6000
MAX_HISTORY_TURN_CHARS = 4000

DEFAULTS = {
    "enabled": False,
    "baseURL": "",
    "apiKey": "",
    "apiKeyEnv": "",
    "model": "",
    "maxEvidence": 6,
    "maxSteps": 6,
    "loopTimeout": 240,
    "writeEnabled": False,
    "tools": [],
    "timeout": 60,
    "maxTokens": 2048,
    "params": {},
}

SYSTEM_PROMPT = (
    "你是 sg-mem 记忆库的检索代理。只依据下面给出的【记忆证据】回答，"
    "不要编造；证据不足就直说缺什么。"
)

DECISION_SYSTEM_PROMPT = (
    "你是服务器端决策代理。根据【记忆证据】和【候选选项】做选择。"
    "只输出一个 JSON 对象，不要多余文字，格式："
    '{"selected": "选项原文（必须来自候选列表）", "answer": "一段结论", '
    '"rationale": "理由，引用证据", "confidence": 0.0到1.0 的数字}。'
    "证据不足时 selected 可以为空字符串，并在 answer 里说明还缺什么。"
)


def resolve_agent_config(config: dict[str, Any]) -> dict[str, Any]:
    """agent 段 + 回退 llm 段。"""
    merged = dict(DEFAULTS)
    section = config.get("agent") if isinstance(config.get("agent"), dict) else {}
    for key in DEFAULTS:
        if key in section:
            merged[key] = section[key]
    llm_cfg = config.get("llm") if isinstance(config.get("llm"), dict) else {}
    for key in ("baseURL", "apiKey", "apiKeyEnv", "model"):
        if not str(merged.get(key) or "").strip() and str(llm_cfg.get(key) or "").strip():
            merged[key] = llm_cfg[key]
    # 请求参数：agent 段未显式配置时回退到 LLM 服务商（maxTokens 保持 agent 自身默认）。
    if "params" not in section and isinstance(llm_cfg.get("params"), dict):
        merged["params"] = dict(llm_cfg["params"])
    if not merged.get("enabled") and section.get("enabled") is not True:
        merged["enabled"] = bool(section.get("enabled"))
    return merged


def ready(config: dict[str, Any]) -> tuple[bool, str]:
    """服务器 agent 是否可用。"""
    agent = resolve_agent_config(config)
    if not agent.get("enabled"):
        return False, "服务器 agent 未启用（配置 agent.enabled=true，并配 llm 服务商）"
    if not str(agent.get("baseURL") or "").strip():
        return False, "服务器 agent 缺少 agent.baseURL（或 llm.baseURL）"
    if not str(agent.get("model") or "").strip():
        return False, "服务器 agent 缺少 agent.model（或 llm.model）"
    return True, ""


def retrieval_evidence(space_dir: str, question: str, payload: dict[str, Any], config: dict[str, Any],
              libraries: list[dict[str, Any]] | None = None,
              vectors_path: str | None = None) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """检索并把证据正文读出来（截断，避免超长 prompt）。"""
    agent = resolve_agent_config(config)
    limit = payload.get("limit")
    limit = min(12, max(1, int(limit))) if isinstance(limit, (int, float)) else int(agent.get("maxEvidence") or 6)
    searched = search_store.search(
        space_dir,
        {"query": question, "limit": limit, **({"type": payload["type"]} if payload.get("type") else {})},
        config.get("embedding") or {}, libraries=libraries, vectors_path=vectors_path)
    rows: list[dict[str, Any]] = []
    for result in searched.get("results") or []:
        entry = memory_store.read_entry(space_dir, str(result.get("uri") or ""))
        if entry is None:
            continue
        body = str(entry.get("body") or "")
        rows.append({
            "uri": entry["uri"],
            "type": entry["type"],
            "title": entry["title"],
            "score": result.get("score"),
            "snippet": result.get("snippet"),
            "content": body[:1500],
        })
    return rows, searched


def _history(payload: dict[str, Any]) -> list[dict[str, str]]:
    """把客户端传的多轮 ``history`` 收敛成合法的 user/assistant 消息。

    只认 ``role`` 为 user/assistant 的纯文本；丢掉 system、空内容与超长项，
    保留最近 ``MAX_HISTORY_TURNS`` 条，总字符超限时从最旧的开始丢。
    """
    raw = payload.get("history")
    if not isinstance(raw, list):
        return []
    turns: list[dict[str, str]] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        role = str(item.get("role") or "").strip()
        content = str(item.get("content") or "").strip()
        if role not in ("user", "assistant") or content == "":
            continue
        turns.append({"role": role, "content": content[:MAX_HISTORY_TURN_CHARS]})
    turns = turns[-MAX_HISTORY_TURNS:]
    while turns and sum(len(turn["content"]) for turn in turns) > MAX_HISTORY_CHARS:
        turns.pop(0)
    # 截断后可能以 assistant 开头，丢掉它，保证上下文从 user 开始（部分服务商要求）。
    while turns and turns[0]["role"] != "user":
        turns.pop(0)
    return turns


def _prompt(question: str, evidence: list[dict[str, Any]],
            history: list[dict[str, str]] | None = None,
            language: str = "auto") -> list[dict[str, str]]:
    evidence_text = json.dumps(evidence, ensure_ascii=False, indent=2) if evidence else "（无匹配记忆）"
    system_text = SYSTEM_PROMPT + answer_language_rule(language)
    return [
        {"role": "system", "content": system_text},
        *(history or []),
        {"role": "user", "content": f"问题：{question}\n\n【记忆证据】\n{evidence_text}"},
    ]


def memory_reflect(space_dir: str, payload: dict[str, Any], config: dict[str, Any],
                 libraries: list[dict[str, Any]] | None = None,
                 vectors_path: str | None = None, language: str = "auto") -> dict[str, Any]:
    """服务器端记忆召回：检索 +（可用时）LLM 综合回答。"""
    question = str(payload.get("question") or payload.get("query") or "").strip()
    if question == "":
        return {"ok": False, "message": "question 不能为空。"}
    evidence, searched = retrieval_evidence(space_dir, question, payload, config, libraries, vectors_path)
    enabled, reason = ready(config)
    base = {"ok": True, "question": question, "evidence": [{k: row[k] for k in ("uri", "type", "title", "score", "snippet")} for row in evidence]}
    if not enabled:
        return {**base, "mode": "retrieval", "answer": None, "note": reason, "searchMode": searched.get("mode")}
    agent = resolve_agent_config(config)
    try:
        with observability.calling("agent", space_dir=space_dir):
            text = llm.chat(agent, _prompt(question, evidence, _history(payload), language),
                            timeout=float(agent.get("timeout") or 60))
    except Exception as exc:  # noqa: BLE001 - 降级为检索结果
        return {**base, "mode": "retrieval", "answer": None,
                "note": f"服务器 agent 调用失败，已降级为检索：{exc}", "searchMode": searched.get("mode")}
    return {**base, "mode": "agent", "answer": text.strip(), "model": agent.get("model"),
            "searchMode": searched.get("mode")}


def _extract_json_object(text: str) -> dict[str, Any]:
    raw = str(text or "").strip()
    if raw.startswith("```"):
        raw = raw.split("\n", 1)[1] if "\n" in raw else raw[3:]
    if raw.rstrip().endswith("```"):
        raw = raw.rstrip()[:-3]
    start = raw.find("{")
    end = raw.rfind("}")
    if start == -1 or end <= start:
        raise RuntimeError("模型输出里没有 JSON 对象")
    parsed = json.loads(raw[start:end + 1])
    if not isinstance(parsed, dict):
        raise RuntimeError("模型输出不是 JSON 对象")
    return parsed


def record_answer(space_dir: str, payload: dict[str, Any], *,
                  layer: str = "self", author: str,
                  author_name: str | None = None) -> dict[str, Any]:
    """记录一条决策答案（不调用 LLM）；供服务端内部决策/冲突处理使用。"""
    question = str(payload.get("question") or "").strip()
    if question == "":
        return {"ok": False, "message": "question 不能为空。"}
    labels = _option_labels(payload.get("options"))
    selected_raw = payload.get("selected")
    selected = [str(item) for item in selected_raw] if isinstance(selected_raw, list) else ([str(selected_raw)] if selected_raw else [])
    answer_raw = payload.get("answer")
    answer = [str(item) for item in answer_raw] if isinstance(answer_raw, list) else ([str(answer_raw)] if answer_raw else [])
    rationale = str(payload.get("rationale") or "").strip()
    confidence = payload.get("confidence")
    confidence = float(confidence) if isinstance(confidence, (int, float)) else None
    record: dict[str, Any] = {
        "question": question,
        "options": labels,
        "selected": selected,
        "answer": answer,
        "rationale": rationale,
        "status": str(payload.get("status") or ("decided" if (selected or answer) else "open")),
        "session": "server-agent",
    }
    if payload.get("id"):
        record["id"] = str(payload["id"])
    if confidence is not None:
        record["confidence"] = confidence
    if payload.get("callerCwd") is not None:
        record["callerCwd"] = str(payload["callerCwd"])
    return memory_store.write_decision(space_dir, record, layer=layer, author=author,
                                       author_name=author_name)


SOUL_MERGE_SYSTEM_PROMPT = (
    "你是 sg-mem 的人物画像维护代理。把【新提交】合并进【当前画像】，输出合并后的完整 Markdown 画像。"
    "规则：保留仍有效的稳定设定；新信息与旧信息冲突时以新提交为准；去重、精简；"
    "不添加具体事实、事件或项目记忆；只输出画像正文，不要解释、不要代码围栏。"
)


def _strip_code_fence(text: str) -> str:
    raw = str(text or "").strip()
    if raw.startswith("```"):
        raw = raw.split("\n", 1)[1] if "\n" in raw else raw[3:]
        if raw.rstrip().endswith("```"):
            raw = raw.rstrip()[:-3]
    return raw.strip()


def merge_soul(space_dir: str, layer: str, user_id: str, content: Any,
               config: dict[str, Any], language: str = "auto") -> dict[str, Any]:
    """把一条新提交合并进 SOUL.md：服务器 agent 负责改写，客户端只提交一次。"""
    text, error = soul.normalize(content)
    if error:
        return {"ok": False, "message": error}
    enabled, reason = ready(config)
    if not enabled:
        return {"ok": False, "message": reason,
                "note": "画像由服务器 agent 合并；请先在服务配置里启用 agent（或 llm）服务商。"}
    agent = resolve_agent_config(config)
    with soul.locked(space_dir, layer, user_id):
        current = soul.read_soul(space_dir, layer, user_id)["content"]
        prompt = [
            {"role": "system", "content": SOUL_MERGE_SYSTEM_PROMPT + content_language_rule(language)},
            {"role": "user", "content": json.dumps({"current": current, "submission": text},
                                                   ensure_ascii=False, indent=2)},
        ]
        try:
            with observability.calling("soul", space_dir=space_dir):
                raw = llm.chat(agent, prompt, timeout=float(agent.get("timeout") or 60))
        except Exception as exc:  # noqa: BLE001 - 不写脏画像
            return {"ok": False, "message": f"画像合并失败：{exc}"}
        merged, error = soul.normalize(_strip_code_fence(raw))
        if error:
            return {"ok": False, "message": f"agent 返回的画像不可用：{error}"}
        saved = soul.write_soul(space_dir, layer, user_id, merged)
        if not saved.get("ok"):
            return saved
    saved.update({"merged": True, "model": agent.get("model")})
    return saved


def _option_labels(options: Any) -> list[str]:
    labels: list[str] = []
    for option in options or []:
        if isinstance(option, dict):
            label = str(option.get("label") or option.get("text") or option.get("value") or "").strip()
        else:
            label = str(option).strip()
        if label:
            labels.append(label)
    return labels


def decide(space_dir: str, payload: dict[str, Any], config: dict[str, Any],
           libraries: list[dict[str, Any]] | None = None,
           vectors_path: str | None = None, *, layer: str = "self",
           author: str, author_name: str | None = None,
           record: bool = True, language: str = "auto") -> dict[str, Any]:
    """服务器端决策：LLM 从选项里选一个。

    ``record=False`` 只返回结论，不写 ``decisions/``；默认写决策记录（后台审计用）。
    """
    question = str(payload.get("question") or "").strip()
    if question == "":
        return {"ok": False, "message": "question 不能为空。"}
    labels = _option_labels(payload.get("options"))
    enabled, reason = ready(config)
    if not enabled:
        return {"ok": False, "message": reason, "note": "可在服务配置里启用 agent 并配置 llm 服务商后再试。"}
    evidence, searched = retrieval_evidence(space_dir, question, payload, config, libraries, vectors_path)
    agent = resolve_agent_config(config)
    prompt = [
        {"role": "system", "content": DECISION_SYSTEM_PROMPT + content_language_rule(language)},
        {"role": "user", "content": json.dumps({
            "question": question,
            "options": labels,
            "context": str(payload.get("context") or ""),
            "evidence": evidence,
        }, ensure_ascii=False, indent=2)},
    ]
    try:
        with observability.calling("decision", space_dir=space_dir):
            text = llm.chat(agent, prompt,
                            timeout=float(payload.get("timeout") or agent.get("timeout") or 60))
        parsed = _extract_json_object(text)
    except Exception as exc:  # noqa: BLE001 - 明确报错，不写脏记录
        return {"ok": False, "message": f"服务器决策失败：{exc}"}
    selected = str(parsed.get("selected") or "").strip()
    answer_text = str(parsed.get("answer") or "").strip()
    rationale = str(parsed.get("rationale") or "").strip()
    confidence = parsed.get("confidence")
    confidence = float(confidence) if isinstance(confidence, (int, float)) else None
    if selected and labels and selected not in labels:
        # 模型给了近似标签（去空格/去标点不同）时贴近原选项
        matched = next((label for label in labels if re.sub(r"\s+", "", label) == re.sub(r"\s+", "", selected)), None)
        selected = matched or ""
    result: dict[str, Any] = {
        "ok": True,
        "selected": selected,
        "answer": answer_text,
        "rationale": rationale,
        "confidence": confidence,
        "evidence": [{k: row[k] for k in ("uri", "type", "title", "score")} for row in evidence],
        "model": agent.get("model"),
        "searchMode": searched.get("mode"),
    }
    if not record:
        return result
    doc: dict[str, Any] = {
        "question": question,
        "options": labels,
        "selected": [selected] if selected else [],
        "answer": [answer_text] if answer_text else [],
        "rationale": rationale,
        "status": "decided" if selected else "undecided",
        "session": "server-agent",
    }
    if payload.get("callerCwd") is not None:
        doc["callerCwd"] = str(payload["callerCwd"])
    if confidence is not None:
        doc["confidence"] = confidence
    saved = memory_store.write_decision(space_dir, doc, layer=layer, author=author,
                                        author_name=author_name)
    if not saved.get("ok"):
        return saved
    return {"ok": True, "id": saved["id"], "uri": saved["uri"], **result}
