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


def chat_message(config: dict[str, Any], messages: list[dict[str, Any]], timeout: float = 60.0,
                 *, tools: list[dict[str, Any]] | None = None,
                 scope: str | None = None, space_dir: str | None = None) -> dict[str, Any]:
    """调一次 chat completions，返回 assistant 消息（文本 + 工具调用）。

    返回 ``{"content": str, "tool_calls": [{"id","name","arguments"}], "model": str}``；
    ``arguments`` 保留服务商给的原始 JSON 字符串，由调用方解析。
    ``tools`` 按 OpenAI function calling 的 schema 传入；为 None 时不带工具。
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
    if tools:
        body_dict["tools"] = tools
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
    response_payload: dict[str, Any] | None = None
    prompt_tokens = completion_tokens = None
    prompt_chars = sum(len(str(item.get("content") or "")) for item in messages)
    with observability.track("llm"):
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                http_status = getattr(response, "status", None)
                payload = json.loads(response.read().decode("utf-8"))
            usage = payload.get("usage") if isinstance(payload, dict) else None
            if isinstance(usage, dict):
                if isinstance(usage.get("prompt_tokens"), int):
                    prompt_tokens = usage["prompt_tokens"]
                if isinstance(usage.get("completion_tokens"), int):
                    completion_tokens = usage["completion_tokens"]
            choices = payload.get("choices") if isinstance(payload, dict) else None
            if not isinstance(choices, list) or not choices:
                raise RuntimeError("LLM 返回没有 choices")
            message = choices[0].get("message") if isinstance(choices[0], dict) else None
            content = message.get("content") if isinstance(message, dict) else None
            content = content if isinstance(content, str) else ""
            raw_calls = message.get("tool_calls") if isinstance(message, dict) else None
            tool_calls: list[dict[str, str]] = []
            for item in raw_calls or []:
                if not isinstance(item, dict):
                    continue
                function = item.get("function") if isinstance(item.get("function"), dict) else {}
                name = str(function.get("name") or "").strip()
                if name == "":
                    continue
                arguments = function.get("arguments")
                if isinstance(arguments, (dict, list)):
                    arguments = json.dumps(arguments, ensure_ascii=False)
                tool_calls.append({"id": str(item.get("id") or ""), "name": name,
                                   "arguments": str(arguments or "{}")})
            if content.strip() == "" and not tool_calls:
                raise RuntimeError("LLM 返回空内容")
            reasoning = message.get("reasoning_content") if isinstance(message, dict) else None
            if not isinstance(reasoning, str):
                reasoning = message.get("reasoning") if isinstance(message, dict) else None
            response_payload = {"content": content, "tool_calls": tool_calls,
                                "reasoning": reasoning if isinstance(reasoning, str) else "",
                                "usage": usage if isinstance(usage, dict) else None}
            return {"content": content, "tool_calls": tool_calls,
                    "reasoning": reasoning if isinstance(reasoning, str) else "",
                    "usage": usage if isinstance(usage, dict) else None,
                    "model": str(config.get("model") or "")}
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
                request=body_dict, response=response_payload,
                prompt_tokens=prompt_tokens, completion_tokens=completion_tokens,
            )


def chat(config: dict[str, Any], messages: list[dict[str, Any]], timeout: float = 60.0,
         *, scope: str | None = None, space_dir: str | None = None) -> str:
    """调一次 chat completions，返回 assistant 文本（不带工具）。

    ``scope`` / ``space_dir`` 只用于运行观测日志（llm_calls 表）；缺省时取
    ``observability.calling()`` 设置的上下文，不影响请求。
    """
    message = chat_message(config, messages, timeout, scope=scope, space_dir=space_dir)
    content = str(message.get("content") or "").strip()
    if content == "":
        raise RuntimeError("LLM 返回空内容")
    return str(message["content"])


def chat_stream(config: dict[str, Any], messages: list[dict[str, Any]], timeout: float = 60.0,
                *, tools: list[dict[str, Any]] | None = None,
                scope: str | None = None, space_dir: str | None = None):
    """流式调 chat completions，逐块产事件。

    产出：

    - ``{"type": "reasoning", "text": "…"}``：思考过程增量（``reasoning_content``）
    - ``{"type": "content", "text": "…"}``：回答正文增量
    - ``{"type": "end", "message": {content, reasoning, tool_calls, model}}``：本轮结束

    失败抛 ``RuntimeError``；观测记录在流结束/中断时落一条 llm_calls。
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
        "temperature": 0.2,
        "stream": True,
    }
    if tools:
        body_dict["tools"] = tools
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
    status, http_status, error_text = "ok", None, None
    response_payload: dict[str, Any] | None = None
    usage_info: dict[str, Any] | None = None
    content_parts: list[str] = []
    reasoning_parts: list[str] = []
    calls: dict[int, dict[str, str]] = {}
    prompt_chars = sum(len(str(item.get("content") or "")) for item in messages)

    with observability.track("llm"):
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                http_status = getattr(response, "status", None)
                for raw in response:
                    line = raw.decode("utf-8", "replace").strip()
                    if line == "" or not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if data == "[DONE]":
                        break
                    try:
                        chunk = json.loads(data)
                    except json.JSONDecodeError:
                        continue
                    usage = chunk.get("usage") if isinstance(chunk, dict) else None
                    if isinstance(usage, dict):
                        usage_info = usage
                    choices = chunk.get("choices") if isinstance(chunk, dict) else None
                    if not isinstance(choices, list) or not choices:
                        continue
                    delta = choices[0].get("delta") if isinstance(choices[0], dict) else None
                    if not isinstance(delta, dict):
                        continue
                    text = delta.get("content")
                    if isinstance(text, str) and text:
                        content_parts.append(text)
                        yield {"type": "content", "text": text}
                    think = delta.get("reasoning_content")
                    if not isinstance(think, str):
                        think = delta.get("reasoning")
                    if isinstance(think, str) and think:
                        reasoning_parts.append(think)
                        yield {"type": "reasoning", "text": think}
                    for item in delta.get("tool_calls") or []:
                        if not isinstance(item, dict):
                            continue
                        index = item.get("index")
                        index = index if isinstance(index, int) else 0
                        slot = calls.setdefault(index, {"id": "", "name": "", "arguments": ""})
                        if item.get("id"):
                            slot["id"] = str(item["id"])
                        function = item.get("function")
                        if isinstance(function, dict):
                            name = function.get("name")
                            if isinstance(name, str) and name and not slot["name"]:
                                slot["name"] = name
                            arguments = function.get("arguments")
                            if isinstance(arguments, str) and arguments:
                                slot["arguments"] += arguments
                            elif isinstance(arguments, (dict, list)):
                                slot["arguments"] += json.dumps(arguments, ensure_ascii=False)
            if not content_parts and not calls:
                raise RuntimeError("LLM 流式返回空内容")
            tool_calls = [
                {"id": slot["id"] or f"call_{index}", "name": slot["name"],
                 "arguments": slot["arguments"] or "{}"}
                for index, slot in sorted(calls.items())
            ]
            response_payload = {
                "content": "".join(content_parts),
                "reasoning": "".join(reasoning_parts),
                "tool_calls": tool_calls,
                "usage": usage_info,
            }
            yield {
                "type": "end",
                "message": {
                    "content": "".join(content_parts),
                    "reasoning": "".join(reasoning_parts),
                    "tool_calls": tool_calls,
                    "usage": usage_info,
                    "model": str(config.get("model") or ""),
                },
            }
        except urllib.error.HTTPError as error:
            status, http_status = "error", error.code
            detail = error.read().decode("utf-8", "replace")[:200]
            error_text = f"LLM 接口 {error.code}：{detail}"
            raise RuntimeError(error_text) from error
        except urllib.error.URLError as error:
            status = "error"
            error_text = f"LLM 接口不可达：{error.reason}"
            raise RuntimeError(error_text) from error
        except GeneratorExit:
            error_text = "client disconnected"
            raise
        except Exception as error:  # noqa: BLE001
            status = "error"
            error_text = str(error) or error.__class__.__name__
            raise
        finally:
            observability.record_llm_call(
                config=config, scope=scope, space_dir=space_dir,
                status=status, http_status=http_status,
                duration_ms=int((time.monotonic() - started) * 1000),
                prompt_chars=prompt_chars,
                output_chars=len("".join(content_parts)) or None,
                error=error_text,
                request=body_dict, response=response_payload,
                prompt_tokens=(usage_info or {}).get("prompt_tokens"),
                completion_tokens=(usage_info or {}).get("completion_tokens"),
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
