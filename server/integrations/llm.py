"""OpenAI 兼容的 chat completions 调用（蒸馏用）。

只支持非流式、JSON 输出约定：``POST {baseURL}/chat/completions``，
``response_format`` 不强制（很多网关不支持），由调用方从文本里剥出 JSON。
失败抛出异常，由 distill 层降级。
"""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from typing import Any

from server.repositories import observability


def llm_ready(config: dict[str, Any]) -> tuple[bool, str]:
    """LLM 路由是否可用。"""
    if not config.get("enabled"):
        return False, "蒸馏未开启（服务配置 llm.enabled=false）"
    if not str(config.get("baseURL") or "").strip():
        return False, "蒸馏缺少 llm.baseURL"
    if not str(config.get("model") or "").strip():
        return False, "蒸馏缺少 llm.model"
    return True, ""


def resolve_api_key(config: dict[str, Any]) -> str | None:
    """按 apiKeyEnv / apiKey 解析鉴权串。"""
    literal = str(config.get("apiKey") or "").strip()
    if literal:
        return literal
    env_name = str(config.get("apiKeyEnv") or "").strip()
    return os.environ.get(env_name) if env_name else None


def chat(config: dict[str, Any], messages: list[dict[str, str]], timeout: float = 60.0,
         *, scope: str | None = None, space_dir: str | None = None) -> str:
    """调一次 chat completions，返回 assistant 文本。

    ``scope`` / ``space_dir`` 只用于运行观测日志（llm_calls 表）；缺省时取
    ``observability.calling()`` 设置的上下文，不影响请求。
    """
    context_scope, context_space = observability.current_call()
    scope = scope or context_scope or "llm"
    space_dir = space_dir or context_space
    base = str(config.get("baseURL") or "").rstrip("/")
    url = f"{base}/chat/completions"
    body_dict: dict[str, Any] = {
        "model": config.get("model"),
        "messages": messages,
        "max_tokens": int(config.get("maxTokens") or 2048),
        # 默认保持旧行为；服务商的请求参数 JSON 会按同名键覆盖它。
        "temperature": 0.2,
    }
    params = config.get("params")
    if isinstance(params, dict):
        body_dict.update(params)
    body = json.dumps(body_dict, ensure_ascii=False).encode("utf-8")
    headers = {"content-type": "application/json"}
    api_key = resolve_api_key(config)
    if api_key:
        headers["authorization"] = f"Bearer {api_key}"
    request = urllib.request.Request(url, data=body, headers=headers, method="POST")

    started = time.monotonic()
    status, http_status, error_text, content = "ok", None, None, ""
    prompt_chars = sum(len(str(item.get("content") or "")) for item in messages)
    with observability.track("llm"):
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                http_status = getattr(response, "status", None)
                payload = json.loads(response.read().decode("utf-8"))
            choices = payload.get("choices") if isinstance(payload, dict) else None
            if not isinstance(choices, list) or not choices:
                raise RuntimeError("LLM 返回没有 choices")
            message = choices[0].get("message") if isinstance(choices[0], dict) else None
            content = message.get("content") if isinstance(message, dict) else None
            if not isinstance(content, str) or content.strip() == "":
                raise RuntimeError("LLM 返回空内容")
            return content
        except urllib.error.HTTPError as error:
            status, http_status = "error", error.code
            detail = error.read().decode("utf-8", "replace")[:200]
            error_text = f"LLM 接口 {error.code}：{detail}"
            raise RuntimeError(error_text) from error
        except urllib.error.URLError as error:
            status = "error"
            error_text = f"LLM 接口不可达：{error.reason}"
            raise RuntimeError(error_text) from error
        except Exception as error:  # noqa: BLE001 - 记录失败原因后原样抛出
            status = "error"
            error_text = str(error) or error.__class__.__name__
            raise
        finally:
            observability.record_llm_call(
                config=config, scope=scope, space_dir=space_dir,
                status=status, http_status=http_status,
                duration_ms=int((time.monotonic() - started) * 1000),
                prompt_chars=prompt_chars,
                output_chars=len(content) if content else None,
                error=error_text,
            )


def extract_json_array(text: str) -> list[Any]:
    """从模型输出里剥出 JSON 数组（容忍 ```json 围栏与前后闲话）。"""
    raw = str(text or "").strip()
    if raw.startswith("```"):
        raw = raw.split("\n", 1)[1] if "\n" in raw else raw[3:]
    if raw.rstrip().endswith("```"):
        raw = raw.rstrip()[:-3]
    start = raw.find("[")
    end = raw.rfind("]")
    if start == -1 or end == -1 or end <= start:
        raise RuntimeError("模型输出里没有 JSON 数组")
    parsed = json.loads(raw[start:end + 1])
    if not isinstance(parsed, list):
        raise RuntimeError("模型输出不是 JSON 数组")
    return parsed
