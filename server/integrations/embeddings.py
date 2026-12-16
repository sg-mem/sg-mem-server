"""嵌入层：内置本地模型（ONNX）与 OpenAI 兼容远程服务两种来源 + 向量工具。

配置来自服务配置文件的 ``embedding`` 段：

- ``provider``：``local``（``server/local_embed.py`` 的白名单 ONNX 模型）或 ``remote``；
- ``local``：``model`` = 目录 id，``modelDir`` 缺省 ``<data>/.models``；
- ``remote``：``baseURL``、``model``、``apiKeyEnv``（从进程环境变量取 key）、``apiKey``。

任何失败都抛出异常，由 search 层降级处理；本模块不吞错。
"""

from __future__ import annotations

import json
import math
import os
import time
import urllib.error
import urllib.request
from typing import Any

from server.integrations import local_embed
from server.repositories import observability


def provider_of(config: dict[str, Any]) -> str:
    value = str(config.get("provider") or "local").strip().lower()
    return "remote" if value == "remote" else "local"


def embedding_ready(config: dict[str, Any], data_dir: str | None = None) -> tuple[bool, str]:
    """向量层是否可用（未开启 / 模型未下载 / 配置不全都算不可用）。"""
    if not config.get("enabled"):
        return False, "向量检索未开启"
    if provider_of(config) == "local":
        available, reason = local_embed.dependencies_available()
        if not available:
            return False, reason
        model = local_embed.get_model(str(config.get("model") or ""))
        if model is None:
            return False, f"未知本地模型：{config.get('model') or '未选择'}"
        root = local_embed.model_root(config, data_dir)
        if not root:
            return False, "未配置本地模型目录"
        missing = local_embed.missing_files(model, root)
        if missing:
            return False, f"本地模型「{model['name']}」未下载完整（缺 {len(missing)} 个文件）"
        return True, ""
    if not str(config.get("baseURL") or "").strip():
        return False, "向量检索缺少 baseURL"
    if not str(config.get("model") or "").strip():
        return False, "向量检索缺少 model"
    return True, ""


def embed_texts(config: dict[str, Any], texts: list[str],
                data_dir: str | None = None, *, scope: str = "search",
                space_dir: str | None = None, as_query: bool = False) -> list[list[float]]:
    """按 provider 分派：本地 ONNX 推理或远程 HTTP 调用。

    ``scope`` / ``space_dir`` 只用于运行观测日志（embed_calls 表）；
    ``as_query`` 表示这批文本是检索查询（本地模型可据此加检索指令前缀）。
    """
    started = time.monotonic()
    status, error_text = "ok", None
    vectors: list[list[float]] = []
    try:
        with observability.track("embed"):
            if provider_of(config) == "local":
                vectors = local_embed.embed_texts(config, texts, data_dir, as_query=as_query)
            else:
                vectors = remote_embed_texts(config, texts)
        return vectors
    except Exception as error:  # noqa: BLE001 - 记录失败原因后原样抛出
        status = "error"
        error_text = str(error) or error.__class__.__name__
        raise
    finally:
        observability.record_embed_call(
            config=config, scope=scope, kind=provider_of(config),
            space_dir=space_dir or data_dir, status=status,
            duration_ms=int((time.monotonic() - started) * 1000),
            inputs=len(texts), chars=sum(len(str(text)) for text in texts),
            dims=len(vectors[0]) if vectors else None, error=error_text,
            texts=texts,
        )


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


def remote_embed_texts(config: dict[str, Any], texts: list[str],
                       timeout: float = 20.0) -> list[list[float]]:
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
