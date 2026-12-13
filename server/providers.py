"""模型服务商：多服务商注册、默认值、空间可用策略与生效解析。

两类服务商：

- ``embedding``：本地 ONNX（``type=local``）或 OpenAI 兼容 ``/embeddings``（``type=remote``）；
- ``llm``：OpenAI 兼容 chat completions，供蒸馏 / Agent / 服务端决策使用。

系统配置存 ``providers`` 列表与 ``defaults``（默认 id）；空间只存「可用」策略
（``spaces.provider_policy_json``，系统管理员配置）和「当前选择」
（``space.settings.providers.<kind>.active``，空间 owner/admin 选择）。
实际生效：空间 active → 系统默认 → 该空间可用列表里的第一个。
"""

from __future__ import annotations

import copy
import os
import re
from typing import Any

from errors import invalid_argument

KINDS = ("embedding", "llm")
KIND_PREFIX = {"embedding": "emb_", "llm": "llm_"}
DEFAULT_MODEL_DIR = ".models"


def _slug(value: str) -> str:
    text = re.sub(r"[^a-z0-9]+", "-", str(value or "").lower()).strip("-")
    return text[:24] or "provider"


def new_id(kind: str, name: str, existing: set[str]) -> str:
    base = KIND_PREFIX[kind] + _slug(name)
    candidate = base
    index = 1
    while candidate in existing:
        index += 1
        candidate = f"{base}-{index}"
    return candidate


def _clean_key(value: Any) -> str:
    return str(value or "").strip()


def _absolute_or_empty(value: Any) -> str:
    text = _clean_key(value)
    if not text or not os.path.isabs(os.path.expanduser(text)):
        return ""
    return os.path.abspath(os.path.expanduser(text))


def _opt_float(raw: dict[str, Any], key: str, default: float | None) -> float | None:
    if key not in raw or raw.get(key) is None or raw.get(key) == "":
        return default
    value = raw.get(key)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise invalid_argument(f"{key} 必须是数字")
    return float(value)


def normalize_provider(kind: str, raw: dict[str, Any], *, existing: dict[str, Any] | None = None) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise invalid_argument(f"{kind} 服务商必须是对象")
    provider_id = _clean_key(raw.get("id"))
    if provider_id and not re.fullmatch(r"[A-Za-z0-9._-]{1,64}", provider_id):
        raise invalid_argument(f"服务商 id 非法：{provider_id}")
    name = _clean_key(raw.get("name")) or provider_id or "未命名服务商"
    enabled = raw.get("enabled", True)
    if not isinstance(enabled, bool):
        raise invalid_argument(f"{name}.enabled 必须是布尔值")
    if kind == "embedding":
        ptype = _clean_key(raw.get("type") or raw.get("provider") or "local")
        if ptype not in ("local", "remote"):
            raise invalid_argument(f"{name}.type 只能是 local/remote")
        model = _clean_key(raw.get("model"))
        if not model:
            raise invalid_argument(f"{name} 缺少 model")
        provider = {
            "id": provider_id,
            "name": name,
            "enabled": enabled,
            "type": ptype,
            "model": model,
            "modelDir": _absolute_or_empty(raw.get("modelDir")),
            "baseURL": _clean_key(raw.get("baseURL")),
            "apiKey": _clean_key(raw.get("apiKey")),
            "apiKeyEnv": _clean_key(raw.get("apiKeyEnv")),
            "dim": int(raw.get("dim") or 0),
        }
        if ptype == "remote" and not provider["baseURL"]:
            raise invalid_argument(f"{name} 是远程服务商，必须填 baseURL")
    elif kind == "llm":
        model = _clean_key(raw.get("model"))
        if not model:
            raise invalid_argument(f"{name} 缺少 model")
        provider = {
            "id": provider_id,
            "name": name,
            "enabled": enabled,
            "baseURL": _clean_key(raw.get("baseURL")),
            "model": model,
            "apiKey": _clean_key(raw.get("apiKey")),
            "apiKeyEnv": _clean_key(raw.get("apiKeyEnv")),
            "maxTokens": int(raw.get("maxTokens") or 2048),
            "temperature": _opt_float(raw, "temperature", 0.2),
            "topP": _opt_float(raw, "topP", None),
        }
        if enabled and not provider["baseURL"]:
            raise invalid_argument(f"{name} 必须填 baseURL")
    else:
        raise invalid_argument(f"未知服务商类型：{kind}")

    # 编辑时前端不回传明文 key：同 id 保留旧 key。
    if existing and not provider["apiKey"]:
        provider["apiKey"] = _clean_key(existing.get("apiKey"))
        if not provider["apiKeyEnv"]:
            provider["apiKeyEnv"] = _clean_key(existing.get("apiKeyEnv"))
    return provider


def normalize_list(kind: str, raw: Any, existing: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise invalid_argument(f"providers.{kind} 必须是数组")
    existing_by_id = {str(item.get("id")): item for item in (existing or []) if item.get("id")}
    ids: set[str] = set()
    result: list[dict[str, Any]] = []
    for item in raw:
        if not isinstance(item, dict):
            raise invalid_argument(f"providers.{kind} 每项必须是对象")
        candidate = dict(item)
        if not _clean_key(candidate.get("id")):
            candidate["id"] = new_id(kind, str(candidate.get("name") or "provider"), ids)
        provider = normalize_provider(kind, candidate, existing=existing_by_id.get(candidate["id"]))
        if provider["id"] in ids:
            raise invalid_argument(f"服务商 id 重复：{provider['id']}")
        ids.add(provider["id"])
        result.append(provider)
    return result


def validate_defaults(defaults: dict[str, Any], providers: dict[str, list[dict[str, Any]]]) -> dict[str, str]:
    raw = defaults if isinstance(defaults, dict) else {}
    result: dict[str, str] = {}
    for kind in KINDS:
        value = _clean_key(raw.get(kind))
        if value and value not in {item["id"] for item in providers.get(kind) or []}:
            raise invalid_argument(f"默认 {kind} 服务商不存在：{value}")
        result[kind] = value
    agent = _clean_key(raw.get("agent"))
    if agent and agent not in {item["id"] for item in providers.get("llm") or []}:
        raise invalid_argument(f"默认 agent 服务商不存在：{agent}")
    result["agent"] = agent or result["llm"]
    return result


def public_view(provider: dict[str, Any]) -> dict[str, Any]:
    view = {key: value for key, value in provider.items() if key != "apiKey"}
    view["hasApiKey"] = bool(provider.get("apiKey"))
    return view


def public_providers(providers: dict[str, list[dict[str, Any]]]) -> dict[str, list[dict[str, Any]]]:
    return {kind: [public_view(item) for item in providers.get(kind) or []] for kind in KINDS}


def legacy_sections(file_cfg: dict[str, Any]) -> tuple[dict[str, list[dict[str, Any]]], dict[str, str]]:
    """老配置（单个 embedding/llm/agent）→ providers + defaults。"""
    embedding = file_cfg.get("embedding") if isinstance(file_cfg.get("embedding"), dict) else {}
    llm = file_cfg.get("llm") if isinstance(file_cfg.get("llm"), dict) else {}
    agent = file_cfg.get("agent") if isinstance(file_cfg.get("agent"), dict) else {}

    embedding_providers: list[dict[str, Any]] = []
    if embedding:
        ptype = "remote" if str(embedding.get("provider") or "local") == "remote" else "local"
        embedding_providers.append({
            "id": "emb_default",
            "name": "默认向量服务",
            "enabled": bool(embedding.get("enabled")),
            "type": ptype,
            "model": str(embedding.get("model") or ""),
            "modelDir": _absolute_or_empty(embedding.get("modelDir")),
            "baseURL": str(embedding.get("baseURL") or ""),
            "apiKey": str(embedding.get("apiKey") or ""),
            "apiKeyEnv": str(embedding.get("apiKeyEnv") or ""),
            "dim": int(embedding.get("dim") or 0),
        })
    llm_provider: list[dict[str, Any]] = []
    merged_llm = {**llm}
    for key in ("baseURL", "model", "apiKey", "apiKeyEnv"):
        if not str(merged_llm.get(key) or "").strip() and str(agent.get(key) or "").strip():
            merged_llm[key] = agent[key]
    if merged_llm.get("baseURL") or merged_llm.get("model"):
        llm_provider.append({
            "id": "llm_default",
            "name": "默认 LLM",
            "enabled": bool(llm.get("enabled") or agent.get("enabled")),
            "baseURL": str(merged_llm.get("baseURL") or ""),
            "model": str(merged_llm.get("model") or ""),
            "apiKey": str(merged_llm.get("apiKey") or ""),
            "apiKeyEnv": str(merged_llm.get("apiKeyEnv") or ""),
            "maxTokens": int(merged_llm.get("maxTokens") or 2048),
            "temperature": 0.2 if merged_llm.get("temperature") is None else float(merged_llm.get("temperature")),
            "topP": None if merged_llm.get("topP") in (None, "") else float(merged_llm.get("topP")),
        })
    providers = {"embedding": embedding_providers, "llm": llm_provider}
    defaults = {
        "embedding": embedding_providers[0]["id"] if embedding_providers else "",
        "llm": llm_provider[0]["id"] if llm_provider else "",
        "agent": llm_provider[0]["id"] if llm_provider else "",
    }
    return providers, defaults


def from_config(file_cfg: dict[str, Any]) -> tuple[dict[str, list[dict[str, Any]]], dict[str, str]]:
    raw = file_cfg.get("providers")
    if isinstance(raw, dict):
        providers = {
            "embedding": normalize_list("embedding", raw.get("embedding"), None),
            "llm": normalize_list("llm", raw.get("llm"), None),
        }
        defaults = validate_defaults(file_cfg.get("providerDefaults") or {}, providers)
        return providers, defaults
    return legacy_sections(file_cfg)


def _enabled(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [item for item in items if item.get("enabled", True)]


def available_for_space(kind: str, providers: dict[str, list[dict[str, Any]]],
                        space: dict[str, Any]) -> list[dict[str, Any]]:
    policy = space.get("providerPolicy") if isinstance(space.get("providerPolicy"), dict) else {}
    allowed = policy.get(kind) if isinstance(policy.get(kind), list) else []
    items = _enabled(providers.get(kind) or [])
    if allowed:
        wanted = {str(item) for item in allowed}
        items = [item for item in items if item.get("id") in wanted]
    return items


def active_for_space(kind: str, providers: dict[str, list[dict[str, Any]]],
                     defaults: dict[str, str], space: dict[str, Any]) -> tuple[dict[str, Any] | None, list[dict[str, Any]], str]:
    items = available_for_space(kind, providers, space)
    if not items:
        return None, [], ""
    settings = space.get("settings") if isinstance(space.get("settings"), dict) else {}
    selection = settings.get("providers") if isinstance(settings.get("providers"), dict) else {}
    active = selection.get(kind) if isinstance(selection.get(kind), dict) else {}
    active_id = str(active.get("active") or "").strip()
    ids = {item.get("id") for item in items}
    if active_id not in ids:
        active_id = ""
    if not active_id:
        default_id = str((defaults or {}).get(kind) or "")
        active_id = default_id if default_id in ids else str(items[0].get("id"))
    chosen = next(item for item in items if item.get("id") == active_id)
    return chosen, items, active_id


def embedding_config(provider: dict[str, Any] | None, config: dict[str, Any]) -> dict[str, Any]:
    if provider is None:
        return {"enabled": False, "provider": "local", "model": "", "modelDir": "", "baseURL": ""}
    model_dir = _absolute_or_empty(provider.get("modelDir"))
    if not model_dir:
        existing = config.get("embedding") if isinstance(config.get("embedding"), dict) else {}
        model_dir = _absolute_or_empty(existing.get("modelDir"))
    return {
        "enabled": bool(provider.get("enabled", True)),
        "provider": str(provider.get("type") or "local"),
        "model": str(provider.get("model") or ""),
        "modelDir": model_dir,
        "baseURL": str(provider.get("baseURL") or ""),
        "apiKey": str(provider.get("apiKey") or ""),
        "apiKeyEnv": str(provider.get("apiKeyEnv") or ""),
        "dim": int(provider.get("dim") or 0),
    }


def llm_config(provider: dict[str, Any] | None) -> dict[str, Any]:
    if provider is None:
        return {"enabled": False, "baseURL": "", "model": "", "apiKey": "", "apiKeyEnv": ""}
    config = {
        "enabled": bool(provider.get("enabled", True)),
        "baseURL": str(provider.get("baseURL") or ""),
        "model": str(provider.get("model") or ""),
        "apiKey": str(provider.get("apiKey") or ""),
        "apiKeyEnv": str(provider.get("apiKeyEnv") or ""),
        "maxTokens": int(provider.get("maxTokens") or 2048),
    }
    if provider.get("temperature") is not None and provider.get("temperature") != "":
        config["temperature"] = float(provider["temperature"])
    if provider.get("topP") is not None and provider.get("topP") != "":
        config["topP"] = float(provider["topP"])
    return config


def config_for_space(space: dict[str, Any], config: dict[str, Any]) -> dict[str, Any]:
    """返回把默认服务商替换成「该空间生效服务商」后的配置副本。"""
    providers = config.get("providers") if isinstance(config.get("providers"), dict) else {"embedding": [], "llm": []}
    defaults = config.get("providerDefaults") if isinstance(config.get("providerDefaults"), dict) else {}
    emb, _items, _emb_id = active_for_space("embedding", providers, defaults, space)
    llm, _items2, _llm_id = active_for_space("llm", providers, defaults, space)
    agent_cfg = dict(config.get("agent") or {})
    llm_cfg = llm_config(llm)
    if llm is not None:
        agent_cfg["baseURL"] = llm_cfg.get("baseURL") or agent_cfg.get("baseURL")
        agent_cfg["model"] = llm_cfg.get("model") or agent_cfg.get("model")
        if llm_cfg.get("apiKey"):
            agent_cfg["apiKey"] = llm_cfg["apiKey"]
        if llm_cfg.get("apiKeyEnv"):
            agent_cfg["apiKeyEnv"] = llm_cfg["apiKeyEnv"]
        # 请求参数跟随所选 LLM 服务商；maxTokens 保持 agent 自身默认/配置。
        for key in ("temperature", "topP"):
            if llm_cfg.get(key) is not None:
                agent_cfg[key] = llm_cfg[key]
    result = dict(config)
    result["embedding"] = embedding_config(emb, config)
    result["llm"] = llm_cfg
    result["agent"] = agent_cfg
    return result
