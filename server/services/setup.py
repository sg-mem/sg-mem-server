"""配置读写：状态 / 检测 / 应用 / 自检。

- 配置只在后台登录后通过 admin API 读写；
- 写到 ``service.json``（保留未知字段），保存后热载；只有 host/port/data_dir 变化需重启；
- 初始化管理员 = 建用户 + 初始空间，一条注册表事务。
"""

from __future__ import annotations

import datetime
import json
import os
import tempfile
import urllib.error
import urllib.request
from typing import Any

from server.core import providers as providers_mod
from server.domain import agent
from server.integrations import embeddings
from server.integrations import local_embed
from server.repositories import db
from server.repositories import registry
from server.repositories import storage


VERSION = 1
DEFAULT_EMBEDDING = {"enabled": False, "provider": "local", "model": "bge-small-zh-v1.5"}
DEFAULT_AGENT = {"enabled": False, "baseURL": "", "apiKeyEnv": "", "model": ""}


def iso_now() -> str:
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def default_config_path() -> str:
    base = os.environ.get("SG_MEM_CONFIG_DIR") or os.path.join(os.path.expanduser("~"), ".sg-mem")
    return os.path.join(base, "service.json")


def service_config_path(data_dir: str, config_path: str | None = None) -> str:
    if config_path:
        return os.path.abspath(os.path.expanduser(config_path))
    return default_config_path()


def read_service_config(data_dir: str, config_path: str | None = None) -> dict[str, Any]:
    path = service_config_path(data_dir, config_path)
    if not os.path.isfile(path):
        return {}
    try:
        with open(path, "r", encoding="utf-8") as handle:
            parsed = json.load(handle)
    except (OSError, json.JSONDecodeError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def completed(config: dict[str, Any]) -> bool:
    setup = config.get("setup")
    return isinstance(setup, dict) and bool(setup.get("completedAt"))


def reload_config(config: dict[str, Any]) -> dict[str, Any]:
    """把 service.json 的热字段合并回当前 config（不重启）。"""
    file_cfg = read_service_config(config["data_dir"], config.get("config_path"))
    result = dict(config)
    for key in ("llm", "embedding", "agent", "capture", "defaults"):
        value = file_cfg.get(key)
        if isinstance(value, dict):
            result[key] = {**(result.get(key) or {}), **value}
    if isinstance(file_cfg.get("providers"), dict):
        result["providers"] = file_cfg["providers"]
    if isinstance(file_cfg.get("providerDefaults"), dict):
        result["providerDefaults"] = file_cfg["providerDefaults"]
    if "embedding" not in file_cfg:
        result["embedding"] = {**(result.get("embedding") or {})}
    if isinstance(file_cfg.get("trash"), dict):
        result["trash"] = {**(result.get("trash") or {}), **file_cfg["trash"]}
    if isinstance(file_cfg.get("spaces"), dict):
        result["spaces"] = {**(result.get("spaces") or {}), **file_cfg["spaces"]}
    if isinstance(file_cfg.get("auth"), dict):
        result["auth"] = {**(result.get("auth") or {}), **file_cfg["auth"]}
    if file_cfg.get("dataDir"):
        result["dataDir"] = file_cfg["dataDir"]
    return result


def bootstrap_admin(config: dict[str, Any], name: str, password: str) -> dict[str, Any]:
    data_root = config["data_dir"]
    db.init_db(data_root)
    password = str(password or "")
    if len(password) < 6:
        return {"ok": False, "message": "管理员密码至少 6 位"}
    result = registry.create_user(data_root, name or "admin", "admin", password=password)
    space = result.get("space")
    if space:
        space_dir = storage.ensure_space_dir(space, data_root, registry.all_spaces(data_root))
        storage.ensure_member_dir(space_dir, result["user"]["id"])
    return {"ok": True, "message": "管理员已创建，请使用该密码登录",
            "user": result["user"], "space": space}


def status(config: dict[str, Any]) -> dict[str, Any]:
    data_dir = config["data_dir"]
    file_cfg = read_service_config(data_dir, config.get("config_path"))
    agent_enabled, agent_reason = agent.ready(config)
    emb_cfg = config.get("embedding") if isinstance(config.get("embedding"), dict) else {}
    embedding_enabled, embedding_reason = embeddings.embedding_ready(emb_cfg, data_dir)
    try:
        user_count = len(registry.list_users(data_dir))
        space_count = len(registry.list_spaces(data_dir, user_id=None, view="all"))
    except Exception:  # noqa: BLE001 - 状态不抛
        user_count = 0
        space_count = 0
    llm_cfg = config.get("llm") if isinstance(config.get("llm"), dict) else {}
    return {
        "ok": True,
        "completed": completed(file_cfg),
        "dataDir": data_dir,
        "usersExist": user_count,
        "spaceCount": space_count,
        "agent": {"enabled": agent_enabled, "reason": agent_reason,
                  "model": agent.resolve_agent_config(config).get("model")},
        "embedding": {
            "enabled": embedding_enabled,
            "reason": embedding_reason,
            "provider": embeddings.provider_of(emb_cfg),
            "model": emb_cfg.get("model"),
            "baseURL": emb_cfg.get("baseURL"),
            "modelDir": local_embed.model_root(emb_cfg, data_dir),
        },
        "llm": {"baseURL": llm_cfg.get("baseURL"), "model": llm_cfg.get("model")},
        "capture": config.get("capture") or {},
        "providers": providers_mod.public_providers(
            config.get("providers") if isinstance(config.get("providers"), dict)
            else {"embedding": [], "llm": []}),
        "providerDefaults": config.get("providerDefaults") or {},
        "trash": config.get("trash") or {},
        "spaces": config.get("spaces") or {},
        "restartRequired": False,
    }


def _probe_json(url: str, payload: dict[str, Any], headers: dict[str, str],
                timeout: float = 10.0) -> dict[str, Any]:
    request = urllib.request.Request(url, data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                                     headers={"content-type": "application/json", **headers},
                                     method="POST")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        detail = error.read().decode("utf-8", "replace")[:150]
        raise RuntimeError(f"HTTP {error.code}：{detail}") from error
    except urllib.error.URLError as error:
        raise RuntimeError(f"不可达：{error.reason}") from error


def probe(kind: str, payload: dict[str, Any], config: dict[str, Any]) -> dict[str, Any]:
    """检测一类配置；成功 ``{ok:true,...}``，失败 ``{ok:false,message}``。"""
    try:
        if kind == "storage":
            directory = os.path.abspath(os.path.expanduser(str(payload.get("dataDir") or config["data_dir"])))
            os.makedirs(directory, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=directory, prefix=".setup-check-", delete=True) as handle:
                handle.write(b"ok")
            return {"ok": True, "dataDir": directory, "writable": True}
        if kind == "embedding":
            section = payload.get("provider") if isinstance(payload.get("provider"), dict) else (
                payload.get("embedding") if isinstance(payload.get("embedding"), dict) else {})
            if isinstance(payload.get("provider"), dict):
                section = providers_mod.embedding_config(payload["provider"], config)
            if embeddings.provider_of(section) == "local":
                model = local_embed.get_model(str(section.get("model") or ""))
                if model is None:
                    return {"ok": False, "message": "未知本地模型：" + str(section.get("model") or "未选择")}
                result = local_embed.smoke_test(section, payload.get("dataDir") or config["data_dir"])
                result["model"] = model["name"]
                return result
            base = str(section.get("baseURL") or DEFAULT_EMBEDDING.get("baseURL") or "").rstrip("/")
            model = str(section.get("model") or DEFAULT_EMBEDDING["model"])
            api_key = str(section.get("apiKey") or "").strip()
            headers = {"authorization": f"Bearer {api_key}"} if api_key else {}
            result = _probe_json(f"{base}/embeddings",
                                 {"model": model, "input": ["sg-mem setup check"]}, headers)
            vector = (result.get("data") or [{}])[0].get("embedding") if isinstance(result, dict) else None
            if not isinstance(vector, list) or not vector:
                return {"ok": False, "message": "嵌入服务返回里没有 data[0].embedding"}
            return {"ok": True, "model": model, "dimensions": len(vector)}
        if kind in ("llm", "agent"):
            if isinstance(payload.get("provider"), dict):
                section = providers_mod.llm_config(payload["provider"])
            else:
                section = (payload.get(kind) if isinstance(payload.get(kind), dict)
                           else payload.get("agent") if isinstance(payload.get("agent"), dict) else {})
            base = str(section.get("baseURL") or "").rstrip("/")
            model = str(section.get("model") or "")
            if not base or not model:
                return {"ok": False, "message": "缺少 baseURL 或 model"}
            api_key = str(section.get("apiKey") or "").strip()
            if not api_key:
                env_name = str(section.get("apiKeyEnv") or "").strip()
                api_key = os.environ.get(env_name, "") if env_name else ""
            headers = {"authorization": f"Bearer {api_key}"} if api_key else {}
            result = _probe_json(f"{base}/chat/completions",
                                 {"model": model,
                                  "messages": [{"role": "user", "content": "只回复 OK"}],
                                  "max_tokens": 8}, headers)
            choices = result.get("choices") if isinstance(result, dict) else None
            if not isinstance(choices, list) or not choices:
                return {"ok": False, "message": "LLM 返回没有 choices（检查地址/模型/密钥）"}
            return {"ok": True, "model": model}
    except Exception as exc:  # noqa: BLE001 - 检测失败按结果返回
        return {"ok": False, "message": str(exc)}
    return {"ok": False, "message": f"未知检测类型：{kind}"}


def apply_setup(config: dict[str, Any], body: dict[str, Any]) -> dict[str, Any]:
    """合并写入 service.json（保留未知字段与令牌），并标记完成。"""
    data_dir = os.path.abspath(os.path.expanduser(str(body.get("dataDir") or config["data_dir"])))
    os.makedirs(data_dir, exist_ok=True)
    config_path = str(config.get("config_path") or service_config_path(data_dir))
    file_cfg = read_service_config(data_dir, config_path)
    file_cfg["dataDir"] = data_dir
    if isinstance(body.get("providers"), dict):
        existing, _old_defaults = providers_mod.from_config(file_cfg)
        normalized = {
            "embedding": providers_mod.normalize_list("embedding",
                                                     body["providers"].get("embedding"),
                                                     existing.get("embedding")),
            "llm": providers_mod.normalize_list("llm",
                                                body["providers"].get("llm"),
                                                existing.get("llm")),
        }
        defaults = providers_mod.validate_defaults(
            body.get("providerDefaults") or file_cfg.get("providerDefaults") or {}, normalized)
        file_cfg["providers"] = normalized
        file_cfg["providerDefaults"] = defaults
    for key in ("embedding", "agent", "llm", "capture", "trash", "spaces", "auth", "defaults"):
        value = body.get(key)
        if isinstance(value, dict):
            merged = {**(file_cfg.get(key) if isinstance(file_cfg.get(key), dict) else {}), **value}
            file_cfg[key] = merged
    file_cfg.setdefault("capture", {"enabled": True})
    file_cfg["setup"] = {"version": VERSION, "completedAt": iso_now()}

    admin_password = str(body.get("adminPassword") or "")
    admin_name = str(body.get("adminName") or "admin").strip() or "admin"
    try:
        has_admin = any(user.get("role") == "admin" and user.get("status") == "active"
                        for user in registry.list_users(data_dir))
    except Exception:
        has_admin = False
    if admin_password:
        if has_admin:
            existing = registry.get_user_by_name(data_dir, admin_name)
            if existing is None or existing.get("role") != "admin":
                return {"ok": False, "message": f"管理员账号不存在：{admin_name}"}
            registry.change_password(data_dir, existing["id"], admin_password)
        else:
            created = bootstrap_admin({**config, "data_dir": data_dir}, admin_name, admin_password)
            if not created.get("ok"):
                return created
    elif not has_admin:
        return {"ok": False, "message": "首次初始化请设置管理员密码（至少 6 位）。"}

    path = os.path.abspath(os.path.expanduser(config_path))
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
    except OSError:
        path = os.path.join(data_dir, ".state", "service.json")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        config_path = path
    temporary = path + ".tmp"
    with open(temporary, "w", encoding="utf-8") as handle:
        handle.write(json.dumps(file_cfg, ensure_ascii=False, indent=2) + "\n")
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temporary, path)
    restart_required = data_dir != config["data_dir"]
    return {"ok": True, "dataDir": data_dir, "restartRequired": restart_required,
            "configPath": path,
            "next": ("数据目录变化：需要重启并迁移数据。" if restart_required else
                     "配置已保存并热生效；监听地址/端口变化需要重启。")}


def selfcheck(config: dict[str, Any]) -> dict[str, Any]:
    """自查：DB、空间目录读写闭环、agent/embedding 状态。"""
    from server.repositories import memory_store
    checks: list[dict[str, Any]] = []
    data_root = config["data_dir"]
    try:
        registry.stats(data_root)
        checks.append({"name": "运行数据库", "ok": True})
    except Exception as exc:  # noqa: BLE001
        checks.append({"name": "运行数据库", "ok": False, "message": str(exc)})
    try:
        spaces = registry.list_spaces(data_root, user_id=None, view="all")
        if spaces:
            space_dir = storage.resolve_space_dir(spaces[0], data_root)
            written = memory_store.write_entry(space_dir, {"type": "note", "id": "_setup-check",
                                                           "title": "安装自检", "content": "可删除"},
                                               layer="self", author=spaces[0]["ownerUserId"])
            got = memory_store.read_entry(space_dir, written.get("uri") or "")
            removed = memory_store.forget_entry(space_dir, {"uri": written.get("uri"), "confirm": True})
            checks.append({"name": "读写删除", "ok": bool(written.get("ok") and got and removed.get("ok"))})
        else:
            checks.append({"name": "读写删除", "ok": True, "message": "还没有空间，跳过"})
    except Exception as exc:  # noqa: BLE001
        checks.append({"name": "读写删除", "ok": False, "message": str(exc)})
    agent_enabled, agent_reason = agent.ready(config)
    checks.append({"name": "agent", "ok": agent_enabled, "message": agent_reason})
    embedding_enabled, embedding_reason = embeddings.embedding_ready(config.get("embedding") or {})
    checks.append({"name": "embedding", "ok": embedding_enabled, "message": embedding_reason})
    core = [item for item in checks if item["name"] in ("运行数据库", "读写删除")]
    return {"ok": all(item["ok"] for item in core), "checks": checks}
