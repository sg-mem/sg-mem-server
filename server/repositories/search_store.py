"""记忆检索：关键词打分 + 可选向量融合。

中英文混排：英文按单词、中文按二元组（外加整段 ≤8 字的短词）切。
向量层打开时（服务配置 ``embedding.enabled``），余弦相似度加权进排序；
任何向量失败都退化成纯关键词，并在结果里带 ``note``。

不建倒排索引：库通常几百条，直接扫 + 打分毫秒级，不会出现「索引过期」。
"""

from __future__ import annotations

import os
import re
import unicodedata
from typing import Any

from server.domain import scope as scope_utils
from server.integrations import embeddings


KEYWORD_WEIGHT = 0.6
VECTOR_WEIGHT = 0.4
BATCH = 64


_CJK_RE = re.compile(r"[\u4e00-\u9fff]+")
# 非空白、非 ASCII 标点的连续片段：保留字母、数字、重音与组合符（天城文 matras 等）。
_WORD_CHUNK_RE = re.compile(r"[^\s\x21-\x2f\x3a-\x40\x5b-\x60\x7b-\x7e]+")
_LATIN_FOLD = str.maketrans({"œ": "oe", "æ": "ae", "ß": "ss", "ø": "o", "ł": "l", "đ": "d"})


def normalize_text(text: Any) -> str:
    """统一大小写、全半角与拉丁重音：café→cafe、DÓNDE→donde；不动中文与天城文。"""
    value = unicodedata.normalize("NFKC", str(text or "")).lower().translate(_LATIN_FOLD)
    out: list[str] = []
    for char in value:
        if "\u00c0" <= char <= "\u024f":
            decomposed = unicodedata.normalize("NFKD", char)
            out.append("".join(part for part in decomposed if not unicodedata.combining(part)))
        else:
            out.append(char)
    return "".join(out)


def tokenize(query: str) -> tuple[list[str], str]:
    """切成关键词：中文二元组 + 短整段；拉丁/天城文等按词切分并折叠重音。"""
    text = normalize_text(query).strip()
    tokens: set[str] = set()
    for chunk in _WORD_CHUNK_RE.findall(text):
        for part in re.findall(r"[\u4e00-\u9fff]+|[^\u4e00-\u9fff]+", chunk):
            if _CJK_RE.fullmatch(part):
                if len(part) == 1:
                    tokens.add(part)
                for index in range(len(part) - 1):
                    tokens.add(part[index:index + 2])
                if len(part) <= 8:
                    tokens.add(part)
            elif len(part) >= 2:
                tokens.add(part)
    return sorted(tokens), text


def keyword_score(entry: dict[str, Any], tokens: list[str], phrase: str) -> float:
    """按标题 / 标签 / 正文 / uri 命中打分。"""
    title = normalize_text(entry.get("title"))
    tags = [normalize_text(tag) for tag in entry.get("tags") or []]
    body = normalize_text(entry.get("body"))
    uri = normalize_text(entry.get("uri"))
    phrase = normalize_text(phrase)
    score = 0.0
    for token in tokens:
        if token in title:
            score += 6
        if any(token in tag for tag in tags):
            score += 4
        if token in body:
            score += 1
        if token in uri:
            score += 2
    if phrase:
        if phrase in title:
            score += 8
        if phrase in body:
            score += 3
    import time

    days = max(0.0, (time.time() * 1000 - float(entry.get("updatedAt") or 0)) / 86400000)
    score += max(0.0, 1 - days / 180) * 1.5
    return score


def snippet_of(entry: dict[str, Any], tokens: list[str], phrase: str) -> str:
    """截一段包含命中词的摘要。"""
    text = re.sub(r"\s+", " ", str(entry.get("body") or "")).strip()
    if not text:
        return ""
    at = -1
    for token in [*tokens, phrase]:
        if not token:
            continue
        index = text.lower().find(token)
        if index != -1 and (at == -1 or index < at):
            at = index
    start = max(0, at - 60) if at != -1 else 0
    piece = text[start:start + 200]
    prefix = "" if start == 0 else "…"
    suffix = "…" if start + 200 < len(text) else ""
    return f"{prefix}{piece}{suffix}"


def _number(value: Any, fallback: float) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return fallback


def search(space_dir: str, payload: dict[str, Any], embedding_config: dict[str, Any],
           libraries: list[dict[str, Any]] | None = None,
           vectors_path: str | None = None,
           retrieval: dict[str, Any] | None = None) -> dict[str, Any]:
    """检索空间内可见条目，返回 ``{ok, results, mode, note?, total}``。

    ``retrieval`` 是空间设置里的 ``settings.retrieval``：mode（keyword/hybrid）、
    topK（未显式传 limit 时的默认条数）、minScore、keywordWeight/vectorWeight。
    """
    query = str(payload.get("query") or "").strip()
    if query == "":
        return {"ok": False, "message": "query 不能为空。"}
    tokens, phrase = tokenize(query)

    from server.repositories.memory_store import scan_entries

    entries = scan_entries(space_dir, libraries or [])
    entry_type = payload.get("type")
    if isinstance(entry_type, str) and entry_type:
        entries = [entry for entry in entries if entry["type"] == entry_type]
    tags = payload.get("tags")
    if isinstance(tags, list) and tags:
        wanted = {str(tag).lower() for tag in tags}
        entries = [entry for entry in entries if any(tag.lower() in wanted for tag in entry["tags"])]
    if not entries:
        return {"ok": True, "results": [], "mode": "keyword", "total": 0}

    scored = [{"entry": entry, "keyword": keyword_score(entry, tokens, phrase)} for entry in entries]
    max_keyword = max((item["keyword"] for item in scored), default=0.0)
    mode = "keyword"
    note = None

    retrieval = retrieval if isinstance(retrieval, dict) else {}
    mode_setting = str(retrieval.get("mode") or "").strip().lower()
    use_vector = mode_setting != "keyword"
    keyword_weight = _number(retrieval.get("keywordWeight"), KEYWORD_WEIGHT)
    vector_weight = _number(retrieval.get("vectorWeight"), VECTOR_WEIGHT)
    min_score = _number(retrieval.get("minScore"), 0.0)
    default_limit = retrieval.get("topK")

    ready, reason = embeddings.embedding_ready(embedding_config, space_dir)
    if use_vector and ready:
        try:
            vectors_path = vectors_path or os.path.join(space_dir, ".state", "vectors.json")
            # 缓存键带来源前缀：本地模型 id 与远程模型名可能同名，不能混用向量。
            model_key = f"{embeddings.provider_of(embedding_config)}:{embedding_config.get('model')}"
            store = embeddings.load_vectors(vectors_path)
            if store["model"] and store["model"] != model_key:
                store = {"version": 1, "model": "", "entries": {}}
            store["model"] = model_key
            missing = []
            for item in scored:
                entry = item["entry"]
                digest = embeddings.entry_hash(entry)
                cached = store["entries"].get(entry["uri"])
                if isinstance(cached, dict) and cached.get("hash") == digest and isinstance(cached.get("vector"), list):
                    item["vector"] = cached["vector"]
                else:
                    missing.append((item, digest))
            for start in range(0, len(missing), BATCH):
                batch = missing[start:start + BATCH]
                computed = embeddings.embed_texts(
                    embedding_config,
                    [f"{item['entry']['title']}\n{' '.join(item['entry']['tags'])}\n{str(item['entry'].get('body') or '')[:4000]}"
                     for item, _ in batch],
                    space_dir,
                )
                for (item, digest), vector in zip(batch, computed):
                    item["vector"] = vector
                    store["entries"][item["entry"]["uri"]] = {"hash": digest, "vector": vector}
            live = {item["entry"]["uri"] for item in scored}
            store["entries"] = {uri: record for uri, record in store["entries"].items() if uri in live}
            embeddings.save_vectors(vectors_path, store)

            query_vector = embeddings.embed_texts(embedding_config, [query], space_dir,
                                                  as_query=True)[0]
            mode = "hybrid"
            for item in scored:
                vector = item.get("vector")
                item["vector_score"] = (embeddings.cosine(query_vector, vector) + 1) / 2 if isinstance(vector, list) else 0.0
        except Exception as error:  # noqa: BLE001 - 降级不阻断检索
            note = f"向量检索降级为关键词：{error}"
    else:
        note = reason

    def combined(item: dict[str, Any]) -> float:
        keyword = 0.0 if max_keyword == 0 else item["keyword"] / max_keyword
        if "vector_score" not in item:
            return keyword
        return keyword * keyword_weight + item["vector_score"] * vector_weight

    scored.sort(key=combined, reverse=True)
    limit = payload.get("limit")
    if isinstance(limit, (int, float)):
        limit = min(50, max(1, int(limit)))
    elif isinstance(default_limit, (int, float)) and default_limit > 0:
        limit = min(50, max(1, int(default_limit)))
    else:
        limit = 8
    results = []
    for item in scored[:limit]:
        entry = item["entry"]
        row = {
            "uri": entry["uri"],
            "type": entry["type"],
            "title": entry["title"],
            "tags": entry["tags"],
            "score": round(combined(item), 3),
            "keywordScore": round(0.0 if max_keyword == 0 else item["keyword"] / max_keyword, 3),
            "updated": entry["updated"],
            "layer": entry.get("layer"),
            "author": entry.get("author"),
            "authorName": entry.get("authorName"),
            "snippet": snippet_of(entry, tokens, phrase),
        }
        if "vector_score" in item:
            row["vectorScore"] = round(item["vector_score"], 3)
        if row["score"] >= min_score:
            results.append(row)
    return {"ok": True, "results": results, "mode": mode, "total": len(entries), "note": note}


# ---------------------------------------------------------------------------
# 会话开始召回：不需要 query 也能给一包「可注入」的记忆
# ---------------------------------------------------------------------------

RECALL_PRIORITY = {
    "preference": 0, "entity": 1, "experience": 2, "event": 3,
    "note": 4, "resource": 5, "wiki": 6, "decision": 7,
}
RECALL_DEFAULT_LIMIT = 8
RECALL_MAX_LIMIT = 30
RECALL_DEFAULT_CHARS = 3000
RECALL_MIN_CHARS = 200
RECALL_MAX_CHARS = 10000


def _recall_snippet(entry: dict[str, Any], limit: int = 200) -> str:
    text = re.sub(r"\s+", " ", str(entry.get("body") or "")).strip()
    if not text:
        return ""
    return text[:limit] + ("…" if len(text) > limit else "")


def recall(space_dir: str, payload: dict[str, Any], embedding_config: dict[str, Any],
           libraries: list[dict[str, Any]] | None = None,
           vectors_path: str | None = None) -> dict[str, Any]:
    """会话开始召回：有 query 走检索，没有 query 按「类型优先级 + 最近更新」取。

    不调用 LLM；返回 ``entries`` 与可直接注入的 ``text``（受 ``maxChars`` 预算约束）。
    """
    libraries = libraries or []
    query = str(payload.get("query") or payload.get("context") or "").strip()
    limit = payload.get("limit")
    limit = min(RECALL_MAX_LIMIT, max(1, int(limit))) if isinstance(limit, (int, float)) else RECALL_DEFAULT_LIMIT
    max_chars = payload.get("maxChars")
    max_chars = (min(RECALL_MAX_CHARS, max(RECALL_MIN_CHARS, int(max_chars)))
                 if isinstance(max_chars, (int, float)) else RECALL_DEFAULT_CHARS)
    entry_type = payload.get("type")
    layer = payload.get("layer")
    layer = layer if layer in ("self", "space") else None
    scope_info = scope_utils.from_payload(payload)
    scope_mode = scope_utils.normalize_mode(payload.get("scopeMode")) or scope_utils.DEFAULT_SCOPE_MODE

    from server.repositories.memory_store import scan_entries

    mode = "recent"
    note = None
    fallback = False
    if query:
        candidate_limit = min(50, max(limit * 3, limit))
        searched = search(space_dir, {"query": query, "limit": candidate_limit,
                                      **({"type": entry_type} if isinstance(entry_type, str) and entry_type else {})},
                          embedding_config, libraries=libraries, vectors_path=vectors_path)
        if not searched.get("ok"):
            return searched
        mode = searched.get("mode") or "keyword"
        note = searched.get("note")
        candidates = searched.get("results") or []
        if layer:
            candidates = [row for row in candidates if row.get("layer") == layer]
        candidates, fallback = scope_utils.filter_entries(candidates, scope_info,
                                                          limit=limit, mode=scope_mode)
        total = len(candidates)
        rows = [{
            "uri": row["uri"], "type": row["type"], "title": row["title"],
            "tags": row.get("tags") or [], "layer": row.get("layer"),
            "author": row.get("author"), "authorName": row.get("authorName"),
            "updated": row.get("updated"), "score": row.get("score"),
            "snippet": row.get("snippet") or "",
        } for row in candidates[:limit]]
    else:
        entries = scan_entries(space_dir, libraries)
        if isinstance(entry_type, str) and entry_type:
            entries = [entry for entry in entries if entry["type"] == entry_type]
        if layer:
            entries = [entry for entry in entries if entry.get("layer") == layer]
        # 先按类型优先级 + 最近更新排好，再由策略按层分组（组内保持这个顺序）。
        entries.sort(key=lambda entry: (RECALL_PRIORITY.get(entry["type"], 9),
                                        -float(entry.get("updatedAt") or 0)))
        entries, fallback = scope_utils.filter_entries(entries, scope_info,
                                                       limit=limit, mode=scope_mode)
        total = len(entries)
        rows = [{
            "uri": entry["uri"], "type": entry["type"], "title": entry["title"],
            "tags": entry.get("tags") or [], "layer": entry.get("layer"),
            "author": entry.get("author"), "authorName": entry.get("authorName"),
            "updated": entry.get("updated"), "score": None,
            "snippet": _recall_snippet(entry),
        } for entry in entries[:limit]]

    included: list[dict[str, Any]] = []
    lines: list[str] = []
    used = 0
    truncated = False
    for row in rows:
        mark = "共享" if row.get("layer") == "space" else "个人"
        line = (f"- [{row['title']}]({row['uri']}) · {row['type']} · {mark}"
                f"{(' · ' + row['snippet']) if row['snippet'] else ''}")
        if used + len(line) + 1 > max_chars - 24:
            if not included:
                room = max_chars - 24 - used - 2
                if room > 20:
                    line = line[:room] + "…"
                    lines.append(line)
                    included.append(row)
            truncated = True
            break
        lines.append(line)
        included.append(row)
        used += len(line) + 1
    text = (f"## 记忆召回（{len(included)} 条）\n" + "\n".join(lines)) if included else ""
    if not rows:
        if scope_mode == "workspace" and scope_info["source"] == "global":
            note = "只取本工作区，但当前没有可用作用域（project_id / pwd / server 都为空）；先配 project.id 或在工作区内运行。"
        elif scope_mode == "workspace":
            note = "本工作区没有可召回的条目（scopeMode=workspace 不做本机/用户级兜底）。"
        else:
            note = note or ("当前作用域没有可召回的条目" if scope_info["source"] != "global"
                            else "当前空间还没有可召回的条目")
    elif truncated:
        note = "；".join(filter(None, [note, f"超出 {max_chars} 字预算，已截断"]))
    return {"ok": True, "mode": mode, "query": query, "total": total,
            "count": len(included), "entries": included, "text": text,
            "truncated": truncated, "fallback": fallback,
            "scopeMode": scope_mode, "scope": scope_info, "note": note}
