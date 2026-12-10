"""OpenAI 兼容的 embedding 调用 + 向量工具。

配置来自服务配置文件（见 ``service.py`` 的 ``embedding`` 段）或环境变量：
``baseURL``、``model``、``apiKeyEnv``（从进程环境变量取 key）、``apiKey``（直接给）。

任何失败都抛出异常，由 search 层降级处理；本模块不吞错。
"""

from __future__ import annotations

import json
import math
import os
import urllib.error
import urllib.request
from typing import Any


def embedding_ready(config: dict[str, Any]) -> tuple[bool, str]:
    """向量层是否可用（未开启/配置不全都算不可用）。"""
    if not config.get("enabled"):
        return False, "向量检索未开启"
    if not str(config.get("baseURL") or "").strip():
        return False, "向量检索缺少 baseURL"
    if not str(config.get("model") or "").strip():
        return False, "向量检索缺少 model"
    return True, ""


def resolve_api_key(config: dict[str, Any]) -> str | None:
    """按 apiKeyEnv / apiKey 解析鉴权串。"""
    literal = str(config.get("apiKey") or "").strip()
    if literal:
        return literal
    env_name = str(config.get("apiKeyEnv") or "").strip()
    if env_name:
        value = os.environ.get(env_name)
        if value:
            return value
    return None


def embed_texts(config: dict[str, Any], texts: list[str], timeout: float = 20.0) -> list[list[float]]:
    """调一次 ``POST {baseURL}/embeddings``，返回与 texts 等长的向量。"""
    if not texts:
        return []
    base = str(config.get("baseURL") or "").rstrip("/")
    url = f"{base}/embeddings"
    body = json.dumps({"model": config.get("model"), "input": texts}, ensure_ascii=False).encode("utf-8")
    headers = {"content-type": "application/json"}
    api_key = resolve_api_key(config)
    if api_key:
        headers["authorization"] = f"Bearer {api_key}"
    request = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        detail = error.read().decode("utf-8", "replace")[:200]
        raise RuntimeError(f"embedding 接口 {error.code}：{detail}") from error
    except urllib.error.URLError as error:
        raise RuntimeError(f"embedding 接口不可达：{error.reason}") from error
    except json.JSONDecodeError as error:
        raise RuntimeError(f"embedding 返回不是 JSON：{error}") from error

    data = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(data, list) or len(data) != len(texts):
        raise RuntimeError("embedding 返回条数不对")
    vectors: list[list[float]] = []
    for item in data:
        vector = item.get("embedding") if isinstance(item, dict) else None
        if not isinstance(vector, list):
            raise RuntimeError("embedding 返回缺少 embedding 数组")
        vectors.append([float(value) for value in vector])
    return vectors


def cosine(left: list[float], right: list[float]) -> float:
    """余弦相似度；维度不一致返回 0。"""
    if not left or not right or len(left) != len(right):
        return 0.0
    dot = sum(l * r for l, r in zip(left, right))
    norm_left = math.sqrt(sum(value * value for value in left))
    norm_right = math.sqrt(sum(value * value for value in right))
    if norm_left == 0.0 or norm_right == 0.0:
        return 0.0
    return dot / (norm_left * norm_right)


def load_vectors(path: str) -> dict[str, Any]:
    """读向量缓存；坏文件按空处理。"""
    try:
        with open(path, "r", encoding="utf-8") as handle:
            parsed = json.load(handle)
    except (OSError, json.JSONDecodeError):
        return {"version": 1, "model": "", "entries": {}}
    if not isinstance(parsed, dict) or parsed.get("version") != 1:
        return {"version": 1, "model": "", "entries": {}}
    entries = parsed.get("entries") if isinstance(parsed.get("entries"), dict) else {}
    return {"version": 1, "model": str(parsed.get("model") or ""), "entries": entries}


def save_vectors(path: str, store: dict[str, Any]) -> None:
    """原子写向量缓存。"""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = f"{path}.tmp"
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump(store, handle, ensure_ascii=False)
    os.replace(tmp, path)


def entry_hash(entry: dict[str, Any]) -> str:
    """标题 / 标签 / 正文指纹。"""
    import hashlib

    text = f"{entry.get('title')}\n{','.join(entry.get('tags') or [])}\n{str(entry.get('body') or '')[:4000]}"
    return hashlib.sha1(text.encode("utf-8")).hexdigest()
