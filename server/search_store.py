"""记忆检索：关键词打分 + 可选向量融合。

中英文混排：英文按单词、中文按二元组（外加整段 ≤8 字的短词）切。
向量层打开时（服务配置 ``embedding.enabled``），余弦相似度加权进排序；
任何向量失败都退化成纯关键词，并在结果里带 ``note``。

不建倒排索引：库通常几百条，直接扫 + 打分毫秒级，不会出现「索引过期」。
"""

from __future__ import annotations

import os
import re
from typing import Any

import embeddings

KEYWORD_WEIGHT = 0.6
VECTOR_WEIGHT = 0.4
BATCH = 64


def tokenize(query: str) -> tuple[list[str], str]:
    """切成关键词：英文单词 + 中文二元组 + 短整段。"""
    text = str(query or "").strip().lower()
    tokens: set[str] = set()
    for word in re.findall(r"[a-z0-9_]+", text):
        if len(word) >= 2:
            tokens.add(word)
    for run in re.findall(r"[\u4e00-\u9fff]+", text):
        if len(run) == 1:
            tokens.add(run)
        for index in range(len(run) - 1):
            tokens.add(run[index:index + 2])
        if len(run) <= 8:
            tokens.add(run)
    return sorted(tokens), text


def keyword_score(entry: dict[str, Any], tokens: list[str], phrase: str) -> float:
    """按标题 / 标签 / 正文 / uri 命中打分。"""
    title = str(entry.get("title") or "").lower()
    tags = [str(tag).lower() for tag in entry.get("tags") or []]
    body = str(entry.get("body") or "").lower()
    uri = str(entry.get("uri") or "").lower()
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


def search(space_dir: str, payload: dict[str, Any], embedding_config: dict[str, Any],
           libraries: list[dict[str, Any]] | None = None,
           vectors_path: str | None = None) -> dict[str, Any]:
    """检索空间内可见条目，返回 ``{ok, results, mode, note?, total}``。"""
    query = str(payload.get("query") or "").strip()
    if query == "":
        return {"ok": False, "message": "query 不能为空。"}
    tokens, phrase = tokenize(query)

    from memory_store import scan_entries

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

    ready, reason = embeddings.embedding_ready(embedding_config, space_dir)
    if ready:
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

            query_vector = embeddings.embed_texts(embedding_config, [query], space_dir)[0]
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
        return keyword * KEYWORD_WEIGHT + item["vector_score"] * VECTOR_WEIGHT

    scored.sort(key=combined, reverse=True)
    limit = payload.get("limit")
    limit = min(50, max(1, int(limit))) if isinstance(limit, (int, float)) else 8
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
        results.append(row)
    return {"ok": True, "results": results, "mode": mode, "total": len(entries), "note": note}
