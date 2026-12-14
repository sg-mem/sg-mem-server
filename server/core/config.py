"""配置模型：pydantic-settings 承载字段校验与环境变量覆盖。

优先级：命令行 > 环境变量 > JSON 配置文件。原生多租户，无租户开关。
"""

from __future__ import annotations

import argparse
import json
import os
from typing import Any

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from server.core import providers as providers_mod


DEFAULT_PORT = 31799


class ServiceSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="DSH_MEMORY_", extra="ignore", populate_by_name=True)

    host: str = "127.0.0.1"
    port: int = DEFAULT_PORT
    data_dir: str | None = Field(default=None, validation_alias=AliasChoices("DSH_MEMORY_DATA", "dataDir"))
    config_path: str | None = Field(default=None, validation_alias=AliasChoices("DSH_MEMORY_CONFIG"))


def default_config_path() -> str:
    """服务端配置目录：``$SG_MEM_CONFIG_DIR`` 或 ``~/.sg-mem``（与记忆数据目录分开）。"""
    base = os.environ.get("SG_MEM_CONFIG_DIR") or os.path.join(os.path.expanduser("~"), ".sg-mem")
    return os.path.join(base, "service.json")


def load_config_file(path: str | None) -> dict[str, Any]:
    if not path:
        return {}
    with open(path, "r", encoding="utf-8") as handle:
        parsed = json.load(handle)
    if not isinstance(parsed, dict):
        raise SystemExit(f"配置文件不是 JSON 对象：{path}")
    return parsed


def resolve_config(args: argparse.Namespace) -> dict[str, Any]:
    explicit_config = args.config or os.environ.get("DSH_MEMORY_CONFIG")
    config_path = os.path.abspath(os.path.expanduser(explicit_config)) if explicit_config else default_config_path()
    file_cfg: dict[str, Any] = {}
    if explicit_config:
        file_cfg = load_config_file(explicit_config)
    elif os.path.exists(config_path):
        file_cfg = load_config_file(config_path)

    data_dir = (args.data_dir or os.environ.get("DSH_MEMORY_DATA")
                or file_cfg.get("dataDir")
                or os.path.join(os.path.expanduser("~"), "sg-mem"))

    host = args.host or os.environ.get("DSH_MEMORY_HOST") or file_cfg.get("host") or "127.0.0.1"
    port = int(args.port or os.environ.get("DSH_MEMORY_PORT") or file_cfg.get("port") or DEFAULT_PORT)

    raw = {
        "host": str(host),
        "port": port,
        "data_dir": str(data_dir),
        "config_path": config_path,
    }
    settings = ServiceSettings.model_validate(raw)
    data_abs = os.path.abspath(os.path.expanduser(settings.data_dir or raw["data_dir"]))

    try:
        providers_cfg, provider_defaults = providers_mod.from_config(file_cfg)
    except Exception:  # noqa: BLE001 - 配置损坏时退回空服务商，服务仍可启动并在后台修
        providers_cfg = {"embedding": [], "llm": []}
        provider_defaults = {"embedding": "", "llm": "", "agent": ""}
    default_emb = next((item for item in providers_cfg["embedding"]
                        if item.get("id") == provider_defaults.get("embedding")), None)
    if default_emb is None:
        default_emb = next((item for item in providers_cfg["embedding"]
                            if item.get("enabled", True)), None)
    default_llm = next((item for item in providers_cfg["llm"]
                        if item.get("id") == provider_defaults.get("llm")), None)
    if default_llm is None:
        default_llm = next((item for item in providers_cfg["llm"]
                            if item.get("enabled", True)), None)
    embedding = providers_mod.embedding_config(default_emb, {})
    # 本地嵌入的模型目录默认固定在记忆库下，避免模型散落；服务商可单独覆盖。
    embedding["modelDir"] = embedding.get("modelDir") or os.path.join(data_abs, ".models")
    llm = providers_mod.llm_config(default_llm)
    capture_cfg = file_cfg.get("capture") if isinstance(file_cfg.get("capture"), dict) else {}
    agent_cfg = file_cfg.get("agent") if isinstance(file_cfg.get("agent"), dict) else {}
    capture_cfg.setdefault("enabled", True)

    trash = file_cfg.get("trash") if isinstance(file_cfg.get("trash"), dict) else {}
    trash = {
        "enabled": bool(trash.get("enabled", True)),
        "path": str(trash.get("path") or "trash"),
        "retentionDays": int(trash.get("retentionDays", 30) or 0),
        "autoPurge": bool(trash.get("autoPurge", True)),
    }
    spaces_cfg = file_cfg.get("spaces") if isinstance(file_cfg.get("spaces"), dict) else {}
    spaces_cfg = {
        "maxPerUser": int(spaces_cfg.get("maxPerUser", 0) or 0),
        "defaultMemoryAccess": str(spaces_cfg.get("defaultMemoryAccess") or "self"),
    }
    auth_cfg = file_cfg.get("auth") if isinstance(file_cfg.get("auth"), dict) else {}
    auth_cfg = {
        "sessionTtlHours": float(auth_cfg.get("sessionTtlHours", 8) or 8),
        "minPasswordLength": int(auth_cfg.get("minPasswordLength", 6) or 6),
    }
    defaults_cfg = file_cfg.get("defaults") if isinstance(file_cfg.get("defaults"), dict) else {}
    return {
        "host": settings.host,
        "port": settings.port,
        "data_dir": data_abs,
        "config_path": os.path.abspath(os.path.expanduser(str(config_path))),
        "embedding": embedding,
        "llm": llm,
        "agent": agent_cfg,
        "providers": providers_cfg,
        "providerDefaults": provider_defaults,
        "capture": capture_cfg,
        "trash": trash,
        "spaces": spaces_cfg,
        "auth": auth_cfg,
        "defaults": defaults_cfg,
    }
