"""系统运维/配置/观测用例。"""

from __future__ import annotations

import argparse
import threading
from typing import Any, Callable

from server.core import config as config_module
from server.core.errors import ApiError, invalid_argument
from server.integrations import embeddings
from server.integrations import local_embed
from server.repositories import observability
from server.repositories import registry
from server.repositories import storage
from server.services import setup


VERSION = "0.6.0"

_DOWNLOADS: dict[str, dict[str, Any]] = {}
_DOWNLOAD_LOCK = threading.Lock()
_DOWNLOAD_MODEL_LOCK = threading.Lock()


def _download_state(model_id: str) -> dict[str, Any] | None:
    with _DOWNLOAD_LOCK:
        state = _DOWNLOADS.get(model_id)
        return dict(state) if state else None


def _set_download(model_id: str, **fields: Any) -> None:
    with _DOWNLOAD_LOCK:
        state = _DOWNLOADS.setdefault(model_id, {"state": "idle", "done": 0, "total": 0, "message": ""})
        state.update(fields)


def _start_download(model: dict[str, Any], root: str, mirror: str | None) -> None:
    def _run() -> None:
        try:
            local_embed.download(
                model, root,
                progress=lambda done, total: _set_download(model["id"], state="downloading",
                                                           done=done, total=total),
                mirror=mirror,
            )
            _set_download(model["id"], state="done", done=local_embed.total_bytes(model),
                          total=local_embed.total_bytes(model))
        except Exception as error:  # noqa: BLE001
            _set_download(model["id"], state="error", message=str(error))

    with _DOWNLOAD_MODEL_LOCK:
        _set_download(model["id"], state="downloading", done=0,
                      total=local_embed.total_bytes(model), message="")
        threading.Thread(target=_run, daemon=True).start()


def embedding_view(config: dict[str, Any]) -> dict[str, Any]:
    emb = config.get("embedding") if isinstance(config.get("embedding"), dict) else {}
    root = local_embed.model_root(emb, config["data_dir"])
    ready, reason = embeddings.embedding_ready(emb, config["data_dir"])
    active = str(emb.get("model") or "")
    models = []
    for entry in local_embed.catalog():
        view = local_embed.describe(entry, root, active)
        view["download"] = _download_state(entry["id"]) or {"state": "idle", "done": 0, "total": 0}
        models.append(view)
    dims = None
    for entry in local_embed.catalog():
        if entry["id"] == active:
            dims = entry["dims"]
    return {
        "ok": True,
        "enabled": bool(emb.get("enabled")),
        "provider": embeddings.provider_of(emb),
        "model": active,
        "dims": dims,
        "ready": ready,
        "reason": reason,
        "modelDir": root,
        "mirror": local_embed.DEFAULT_MIRROR,
        "models": models,
    }


def embedding_download(*, config: dict[str, Any], body: dict[str, Any]) -> dict[str, Any]:
    model = local_embed.get_model(str(body.get("id") or ""))
    if model is None:
        raise invalid_argument(f"未知模型：{body.get('id')}")
    root = local_embed.model_root(config.get("embedding") or {}, config["data_dir"])
    if not root:
        raise invalid_argument("未配置本地模型目录")
    if local_embed.installed(model, root):
        return {"ok": True, "message": "模型已下载", "models": embedding_view(config)["models"]}
    state = _download_state(model["id"])
    if state and state.get("state") == "downloading":
        return {"ok": True, "message": "下载已在进行"}
    _start_download(model, root, str(body.get("mirror") or "").strip() or None)
    return {"ok": True, "message": f"开始下载 {model['name']}"}


def embedding_remove(*, config: dict[str, Any], body: dict[str, Any]) -> dict[str, Any]:
    model = local_embed.get_model(str(body.get("id") or ""))
    if model is None:
        raise invalid_argument(f"未知模型：{body.get('id')}")
    root = local_embed.model_root(config.get("embedding") or {}, config["data_dir"])
    local_embed.remove(model, root)
    _set_download(model["id"], state="idle", done=0, total=0, message="")
    return {"ok": True, "message": f"已删除 {model['name']}"}


def config_probe(*, config: dict[str, Any], body: dict[str, Any]) -> dict[str, Any]:
    kind = str(body.get("kind") or "").strip()
    if kind not in {"embedding", "llm", "agent", "storage"}:
        raise invalid_argument(f"未知检测类型：{kind}")
    return setup.probe(kind, body, config)


def read_config(*, config: dict[str, Any]) -> dict[str, Any]:
    return setup.status(config)


def apply_config(*, config: dict[str, Any], body: dict[str, Any], actor_user_id: str) -> tuple[dict[str, Any], dict[str, Any] | None]:
    if isinstance(body.get("trash"), dict):
        trash = body["trash"]
        if trash.get("enabled", True):
            storage.validate_trash_path(config["data_dir"], str(trash.get("path") or "trash"))
    result = setup.apply_setup(config, body)
    new_config = None
    if result.get("ok"):
        new_config = config_module.resolve_config(argparse.Namespace(
            config=config.get("config_path"), data_dir=config.get("data_dir"),
            host=None, port=None))
        registry.audit(config["data_dir"], actor_kind="admin_session",
                       actor_user_id=actor_user_id, action="system.config.update")
    return result, new_config


def restart_service(*, restart_callback: Callable[[], None] | None) -> dict[str, Any]:
    if restart_callback is None:
        raise ApiError("internal", "当前运行模式不支持重启")
    threading.Thread(target=restart_callback, daemon=True).start()
    return {"ok": True, "message": "服务正在重启…"}


def health(*, config: dict[str, Any]) -> dict[str, Any]:
    data_root = config["data_dir"]
    try:
        counts = registry.stats(data_root)
        ok, error = True, None
    except Exception as exc:  # noqa: BLE001
        counts, ok, error = {}, False, str(exc)
    return {"ok": ok, "version": VERSION, "dataDir": data_root,
            "configPath": config.get("config_path"), "counts": counts,
            "capture": {"lines": 0, "files": 0}, "error": error}


def stats(*, data_root: str) -> dict[str, Any]:
    return {"ok": True, "dataDir": data_root, "counts": registry.stats(data_root)}


def audit_list(*, data_root: str, limit: int = 100, space_id: str | None = None) -> dict[str, Any]:
    return {"ok": True, "events": registry.list_audit(data_root, limit=limit, space_id=space_id)}


def observability_summary(*, data_root: str, hours: int = 24) -> dict[str, Any]:
    return {"ok": True, **observability.summary(data_root, hours=hours)}


def observability_llm_detail(*, data_root: str, call_id: int) -> dict[str, Any]:
    call = observability.get_llm_call(data_root, int(call_id))
    if call is None:
        raise ApiError("not_found", "LLM 调用记录不存在")
    return {"ok": True, "call": call}


def observability_embed_detail(*, data_root: str, call_id: int) -> dict[str, Any]:
    call = observability.get_embed_call(data_root, int(call_id))
    if call is None:
        raise ApiError("not_found", "嵌入调用记录不存在")
    return {"ok": True, "call": call}


def observability_llm(*, data_root: str, limit: int = 100, offset: int = 0,
                      status: str | None = None, scope: str | None = None,
                      space_id: str | None = None) -> dict[str, Any]:
    calls = observability.list_llm_calls(data_root, limit=limit, offset=offset,
                                         status=status, scope=scope, space_id=space_id)
    return {"ok": True, "calls": calls}


def observability_embed(*, data_root: str, limit: int = 100, offset: int = 0,
                        status: str | None = None, scope: str | None = None,
                        space_id: str | None = None) -> dict[str, Any]:
    calls = observability.list_embed_calls(data_root, limit=limit, offset=offset,
                                           status=status, scope=scope, space_id=space_id)
    return {"ok": True, "calls": calls}


def observability_queues(*, config: dict[str, Any]) -> dict[str, Any]:
    snapshot = observability.queue_snapshot(config)
    with _DOWNLOAD_LOCK:
        snapshot["downloads"] = [{"modelId": model_id, **state}
                                 for model_id, state in sorted(_DOWNLOADS.items())]
    return {"ok": True, **snapshot}
