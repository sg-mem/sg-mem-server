"""网页安装向导：状态 / 检测 / 应用 / 自检。

设计见 ``docs/web-install.md``。约束：

- 只在**回环地址**可用；安装期用一次性 ``setupToken``（服务启动时生成，页面同源下发）。
- 写完配置置 ``setup.completedAt``；当前进程不热载配置，返回 ``restartRequired: true``。
- 不覆盖未在向导里出现的字段（``adminToken``、``token``、未知键都保留）。
"""

from __future__ import annotations

import json
import os
import secrets
import datetime
import tempfile
import urllib.error
import urllib.request
from typing import Any

import agent
import embeddings
import memory_store
import users

VERSION = 1
DEFAULT_EMBEDDING = {"enabled": False, "provider": "local", "baseURL": "http://127.0.0.1:11434/v1", "model": "bge-m3"}
DEFAULT_AGENT = {"enabled": False, "baseURL": "", "apiKeyEnv": "", "model": ""}


def iso_now() -> str:
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def new_setup_token() -> str:
    return "setup_" + secrets.token_hex(16)


def default_config_path() -> str:
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
    return os.path.join(base, "sg-mem", "service.json")


def service_config_path(data_dir: str, config_path: str | None = None) -> str:
    if config_path:
        return os.path.abspath(os.path.expanduser(config_path))
    # 兼容旧版：配置曾放在 <data_dir>/.state/service.json
    legacy = os.path.join(data_dir, ".state", "service.json")
    if os.path.isfile(legacy):
        return legacy
    preferred = default_config_path()
    parent = os.path.dirname(preferred)
    if os.path.isdir(parent) and os.access(parent, os.W_OK | os.X_OK):
        return preferred
    # XDG 目录不可写（受限环境/测试）时回退旧位置
    if os.access(os.path.dirname(os.path.dirname(legacy)) or data_dir, os.W_OK | os.X_OK) or os.path.isdir(data_dir):
        return legacy
    return preferred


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


def status(config: dict[str, Any]) -> dict[str, Any]:
    data_dir = config["data_dir"]
    file_cfg = read_service_config(data_dir, config.get("config_path"))
    agent_enabled, agent_reason = agent.ready(config)
    embedding_enabled, embedding_reason = embeddings.embedding_ready(config.get("embedding") or {})
    try:
        user_count = len(users.list_users(data_dir)) if config.get("multiUser") else 0
    except Exception:  # noqa: BLE001 - 状态不抛
        user_count = 0
    emb = config.get("embedding") if isinstance(config.get("embedding"), dict) else {}
    llm_cfg = config.get("llm") if isinstance(config.get("llm"), dict) else {}
    return {
        "ok": True,
        "completed": completed(file_cfg),
        "dataDir": data_dir,
        "multiUser": bool(config.get("multiUser")),
        "usersExist": user_count,
        "agent": {"enabled": agent_enabled, "reason": agent_reason, "model": agent.resolve_agent_config(config).get("model")},
        "embedding": {"enabled": embedding_enabled, "reason": embedding_reason, "baseURL": emb.get("baseURL"), "model": emb.get("model")},
        "llm": {"baseURL": llm_cfg.get("baseURL"), "model": llm_cfg.get("model")},
        "capture": config.get("capture") or {},
        "restartRequired": False,
    }


def _probe_json(url: str, payload: dict[str, Any], headers: dict[str, str], timeout: float = 10.0) -> dict[str, Any]:
    request = urllib.request.Request(url, data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                                     headers={"content-type": "application/json", **headers}, method="POST")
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
            section = payload.get("embedding") if isinstance(payload.get("embedding"), dict) else {}
            base = str(section.get("baseURL") or DEFAULT_EMBEDDING["baseURL"]).rstrip("/")
            model = str(section.get("model") or DEFAULT_EMBEDDING["model"])
            api_key = str(section.get("apiKey") or "").strip()
            headers = {"authorization": f"Bearer {api_key}"} if api_key else {}
            result = _probe_json(f"{base}/embeddings", {"model": model, "input": ["sg-mem setup check"]}, headers)
            vector = (result.get("data") or [{}])[0].get("embedding") if isinstance(result, dict) else None
            if not isinstance(vector, list) or not vector:
                return {"ok": False, "message": "嵌入服务返回里没有 data[0].embedding"}
            return {"ok": True, "model": model, "dimensions": len(vector)}
        if kind in ("llm", "agent"):
            section = payload.get(kind) if isinstance(payload.get(kind), dict) else payload.get("agent") if isinstance(payload.get("agent"), dict) else {}
            base = str(section.get("baseURL") or "").rstrip("/")
            model = str(section.get("model") or "")
            if not base or not model:
                return {"ok": False, "message": "缺少 baseURL 或 model"}
            api_key = str(section.get("apiKey") or "").strip()
            if not api_key:
                env_name = str(section.get("apiKeyEnv") or "").strip()
                api_key = os.environ.get(env_name, "") if env_name else ""
            headers = {"authorization": f"Bearer {api_key}"} if api_key else {}
            result = _probe_json(f"{base}/chat/completions", {"model": model, "messages": [{"role": "user", "content": "只回复 OK"}], "max_tokens": 8}, headers)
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
    multi_user = body.get("multiUser")
    if multi_user is not None and not isinstance(multi_user, bool):
        return {"ok": False, "message": "multiUser 必须是布尔值"}
    os.makedirs(data_dir, exist_ok=True)
    config_path = str(config.get("config_path") or service_config_path(data_dir))
    # 读取现有配置（保留未知字段/令牌）
    file_cfg = read_service_config(data_dir, config_path)
    file_cfg["dataDir"] = data_dir
    file_cfg["multiUser"] = bool(multi_user if multi_user is not None else file_cfg.get("multiUser", False))
    for key in ("embedding", "agent", "llm", "capture"):
        value = body.get(key)
        if isinstance(value, dict):
            merged = {**(file_cfg.get(key) if isinstance(file_cfg.get(key), dict) else {}), **value}
            file_cfg[key] = merged
    file_cfg.setdefault("capture", {"enabled": True})
    file_cfg["setup"] = {"version": VERSION, "completedAt": iso_now()}

    admin_password = str(body.get("adminPassword") or "")
    admin_name = str(body.get("adminName") or "admin").strip() or "admin"
    if file_cfg.get("multiUser"):
        if admin_password:
            admin_result = users.upsert_admin(data_dir, admin_name, admin_password)
            if not admin_result.get("ok"):
                return {"ok": False, "message": admin_result.get("message") or "管理员初始化失败"}
        else:
            try:
                reg = users.load_registry(data_dir)
                admins = [u for u in reg.get("users", []) if u.get("role") == "admin" and not u.get("disabled")]
            except Exception:
                admins = []
            if not admins:
                return {"ok": False, "message": "多用户模式首次初始化请设置管理员密码（至少 6 位）。"}

    # 写入目标：优先配置路径（与记忆库目录分离）；不可写则回退旧位置
    path = os.path.abspath(os.path.expanduser(config_path))
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
    except OSError:
        path = os.path.join(data_dir, ".state", "service.json")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        config_path = path
    temporary = path + ".tmp"
    with open(temporary, "w", encoding="utf-8") as handle:
        history = json.dumps(file_cfg, ensure_ascii=False, indent=2) + "\n"
        handle.write(history)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temporary, path)
    return {"ok": True, "dataDir": data_dir, "restartRequired": True, "configPath": path,
            "next": "配置已保存。点“重启服务”立即生效（或手动重启 sg-mem 服务）。"}


def selfcheck(data_dir: str, config: dict[str, Any]) -> dict[str, Any]:
    """自查：库可写、写读删闭环、agent/embedding 状态。"""
    checks: list[dict[str, Any]] = []
    try:
        memory_store.ensure_layout(data_dir)
        written = memory_store.write_entry(data_dir, {"type": "note", "id": "_setup-check", "title": "安装自检", "content": "可删除"})
        got = memory_store.read_entry(data_dir, written["uri"])
        removed = memory_store.forget_entry(data_dir, {"uri": written["uri"], "confirm": True})
        checks.append({"name": "读写删除", "ok": bool(written.get("ok") and got and removed.get("ok"))})
    except Exception as exc:  # noqa: BLE001
        checks.append({"name": "读写删除", "ok": False, "message": str(exc)})
    agent_enabled, agent_reason = agent.ready(config)
    checks.append({"name": "agent", "ok": agent_enabled, "message": agent_reason})
    embedding_enabled, embedding_reason = embeddings.embedding_ready(config.get("embedding") or {})
    checks.append({"name": "embedding", "ok": embedding_enabled, "message": embedding_reason})
    return {"ok": all(item["ok"] for item in checks), "checks": checks}
