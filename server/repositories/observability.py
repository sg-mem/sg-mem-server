"""运行观测：LLM 请求日志、嵌入处理日志、在途计数与后台队列快照。

设计取向：
- 日志落 ``runtime.db`` 的 ``llm_calls`` / ``embed_calls`` 两张表，只存元信息
  （模型、端点、耗时、字符数、状态、错误摘要），不存正文与密钥；
- 单表保留最近 5000 条，超出按 id 截断，避免无限增长；
- 在途计数只活在进程内（重启归零），用来回答「现在有多少调用在跑」；
- 队列快照不落库，按需从调度器状态、蒸馏草稿、模型下载与 cron 计算。
"""

from __future__ import annotations

import datetime
import json
import logging
import os
import threading
from contextlib import contextmanager
from typing import Any, Iterator

from server.repositories import db


log = logging.getLogger("sg-mem.observability")

MAX_ROWS = 5000
MAX_PAYLOAD_CHARS = 20000
MAX_ERROR_CHARS = 400

_INFLIGHT: dict[str, int] = {}
_INFLIGHT_LOCK = threading.Lock()
_DATA_ROOT = ""


def configure(data_root: str | None) -> None:
    """绑定运行数据库所在目录；空值表示关闭写日志（单测默认）。"""
    global _DATA_ROOT
    _DATA_ROOT = str(data_root or "")


def data_root() -> str:
    return _DATA_ROOT


def space_id_from_dir(path: str | None) -> str | None:
    """从空间目录反推 space_id：``<data>/spaces/<id>/...``；推不出返回 None。"""
    text = str(path or "").rstrip("/\\")
    if not text:
        return None
    name = os.path.basename(text)
    parent = os.path.basename(os.path.dirname(text))
    if parent == "spaces" and name:
        return name
    return None


# ---------------------------------------------------------------------------
# 调用上下文（scope / 空间）：调用方用 ``with calling(...)`` 包住 llm.chat，
# 这样 llm.chat 不必改签名，测试里替换成假实现也不受影响。
# ---------------------------------------------------------------------------

_CALL_CONTEXT = threading.local()


@contextmanager
def calling(scope: str, space_dir: str | None = None) -> Iterator[None]:
    previous = getattr(_CALL_CONTEXT, "value", None)
    _CALL_CONTEXT.value = (scope, space_dir)
    try:
        yield
    finally:
        _CALL_CONTEXT.value = previous


def current_call() -> tuple[str | None, str | None]:
    value = getattr(_CALL_CONTEXT, "value", None)
    if isinstance(value, tuple) and len(value) == 2:
        return value
    return None, None


# ---------------------------------------------------------------------------
# 在途计数
# ---------------------------------------------------------------------------


@contextmanager
def track(kind: str) -> Iterator[None]:
    with _INFLIGHT_LOCK:
        _INFLIGHT[kind] = _INFLIGHT.get(kind, 0) + 1
    try:
        yield
    finally:
        with _INFLIGHT_LOCK:
            _INFLIGHT[kind] = max(0, _INFLIGHT.get(kind, 0) - 1)


def inflight() -> dict[str, int]:
    with _INFLIGHT_LOCK:
        return dict(_INFLIGHT)


# ---------------------------------------------------------------------------
# 写入
# ---------------------------------------------------------------------------


def _maybe_prune(conn: Any, table: str) -> None:
    if table not in ("llm_calls", "embed_calls"):
        raise ValueError(f"未知日志表：{table}")
    row = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()
    count = int(row[0] if row else 0)
    if count <= MAX_ROWS + 500:
        return
    conn.execute(
        f"DELETE FROM {table} WHERE id <= (SELECT MAX(id) - ? FROM {table})",
        (MAX_ROWS,),
    )


def _clip(value: str | None, limit: int = MAX_ERROR_CHARS) -> str | None:
    text = str(value or "").strip()
    if not text:
        return None
    return text[:limit]


def _json_clip(value: Any, limit: int = MAX_PAYLOAD_CHARS) -> str | None:
    if value is None:
        return None
    try:
        text = json.dumps(value, ensure_ascii=False)
    except (TypeError, ValueError):
        text = str(value)
    if not text.strip():
        return None
    return text[:limit]


def record_llm_call(*, scope: str, status: str, duration_ms: int,
                    config: dict[str, Any] | None = None,
                    space_dir: str | None = None, space_id: str | None = None,
                    http_status: int | None = None,
                    prompt_chars: int | None = None,
                    output_chars: int | None = None,
                    error: str | None = None,
                    request: dict[str, Any] | None = None,
                    response: dict[str, Any] | None = None,
                    prompt_tokens: int | None = None,
                    completion_tokens: int | None = None) -> None:
    """记一条 LLM 调用；写失败只告警，绝不影响调用本身。"""
    root = _DATA_ROOT
    if not root or not os.path.isdir(root):
        return
    config = config or {}
    prompt_tokens = prompt_tokens if isinstance(prompt_tokens, int) else None
    completion_tokens = completion_tokens if isinstance(completion_tokens, int) else None
    params = config.get("params") if isinstance(config.get("params"), dict) else {}
    params_json = None
    if params:
        try:
            params_json = json.dumps(params, ensure_ascii=False)[:2000]
        except (TypeError, ValueError):
            params_json = None
    try:
        with db.write_tx(root) as conn:
            conn.execute(
                "INSERT INTO llm_calls(ts, scope, space_id, model, endpoint, status,"
                " http_status, duration_ms, prompt_chars, output_chars, params_json, error,"
                " request_json, response_json, prompt_tokens, completion_tokens)"
                " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (db.iso_now(), scope, space_id or space_id_from_dir(space_dir),
                 str(config.get("model") or "") or None,
                 str(config.get("baseURL") or "") or None,
                 "error" if status != "ok" else "ok", http_status,
                 max(0, int(duration_ms)), prompt_chars, output_chars,
                 params_json, _clip(error), _json_clip(request), _json_clip(response),
                 prompt_tokens, completion_tokens),
            )
            _maybe_prune(conn, "llm_calls")
    except Exception as exc:  # noqa: BLE001 - 观测不能反过来打断调用
        log.warning("写 llm_calls 失败：%s", exc)


def record_embed_call(*, scope: str, kind: str, status: str, duration_ms: int,
                      config: dict[str, Any] | None = None,
                      space_dir: str | None = None, space_id: str | None = None,
                      inputs: int | None = None, chars: int | None = None,
                      dims: int | None = None, error: str | None = None,
                      texts: list[str] | None = None) -> None:
    root = _DATA_ROOT
    if not root or not os.path.isdir(root):
        return
    config = config or {}
    request_payload = {
        "provider": kind,
        "model": config.get("model"),
        "endpoint": config.get("baseURL"),
        "scope": scope,
        "inputs": inputs,
        "chars": chars,
        "texts": [str(text) for text in (texts or [])],
    }
    response_payload = {"dims": dims, "count": inputs}
    try:
        with db.write_tx(root) as conn:
            conn.execute(
                "INSERT INTO embed_calls(ts, scope, space_id, kind, model, status,"
                " duration_ms, inputs, chars, dims, error, request_json, response_json)"
                " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (db.iso_now(), scope, space_id or space_id_from_dir(space_dir),
                 kind, str(config.get("model") or "") or None,
                 "error" if status != "ok" else "ok",
                 max(0, int(duration_ms)), inputs, chars, dims, _clip(error),
                 _json_clip(request_payload), _json_clip(response_payload)),
            )
            _maybe_prune(conn, "embed_calls")
    except Exception as exc:  # noqa: BLE001
        log.warning("写 embed_calls 失败：%s", exc)


# ---------------------------------------------------------------------------
# 读取
# ---------------------------------------------------------------------------


def _llm_row(row: Any) -> dict[str, Any]:
    params = None
    if row["params_json"]:
        try:
            params = json.loads(row["params_json"])
        except json.JSONDecodeError:
            params = None
    return {
        "id": row["id"], "ts": row["ts"], "scope": row["scope"],
        "spaceId": row["space_id"], "model": row["model"], "endpoint": row["endpoint"],
        "status": row["status"], "httpStatus": row["http_status"],
        "durationMs": row["duration_ms"], "promptChars": row["prompt_chars"],
        "outputChars": row["output_chars"], "params": params, "error": row["error"],
        "hasPayload": bool(row["request_json"] or row["response_json"]),
        "promptTokens": row["prompt_tokens"] if isinstance(row["prompt_tokens"], int) else None,
        "completionTokens": (row["completion_tokens"]
                             if isinstance(row["completion_tokens"], int) else None),
    }


def _embed_row(row: Any) -> dict[str, Any]:
    return {
        "id": row["id"], "ts": row["ts"], "scope": row["scope"],
        "spaceId": row["space_id"], "kind": row["kind"], "model": row["model"],
        "status": row["status"], "durationMs": row["duration_ms"],
        "inputs": row["inputs"], "chars": row["chars"], "dims": row["dims"],
        "error": row["error"],
        "hasPayload": bool(row["request_json"] or row["response_json"]),
    }


def list_llm_calls(data_root: str, *, limit: int = 100, offset: int = 0,
                   status: str | None = None, scope: str | None = None,
                   space_id: str | None = None) -> list[dict[str, Any]]:
    limit = min(500, max(1, int(limit)))
    offset = max(0, int(offset))
    where: list[str] = []
    args: list[Any] = []
    if status in ("ok", "error"):
        where.append("status = ?")
        args.append(status)
    if scope:
        where.append("scope = ?")
        args.append(scope)
    if space_id:
        where.append("space_id = ?")
        args.append(space_id)
    clause = f" WHERE {' AND '.join(where)}" if where else ""
    with db.connection(data_root) as conn:
        rows = conn.execute(
            f"SELECT * FROM llm_calls{clause} ORDER BY id DESC LIMIT ? OFFSET ?",
            (*args, limit, offset),
        ).fetchall()
    return [_llm_row(row) for row in rows]


def get_llm_call(data_root: str, call_id: int) -> dict[str, Any] | None:
    with db.connection(data_root) as conn:
        row = conn.execute("SELECT * FROM llm_calls WHERE id = ?", (int(call_id),)).fetchone()
    if row is None:
        return None

    def _load(raw: Any) -> Any:
        if not raw:
            return None
        try:
            return json.loads(raw)
        except (TypeError, json.JSONDecodeError):
            return raw

    item = _llm_row(row)
    item["request"] = _load(row["request_json"])
    item["response"] = _load(row["response_json"])
    return item


def get_embed_call(data_root: str, call_id: int) -> dict[str, Any] | None:
    with db.connection(data_root) as conn:
        row = conn.execute("SELECT * FROM embed_calls WHERE id = ?",
                           (int(call_id),)).fetchone()
    if row is None:
        return None

    def _load(raw: Any) -> Any:
        if not raw:
            return None
        try:
            return json.loads(raw)
        except (TypeError, json.JSONDecodeError):
            return raw

    item = _embed_row(row)
    item["request"] = _load(row["request_json"])
    item["response"] = _load(row["response_json"])
    return item


def list_embed_calls(data_root: str, *, limit: int = 100, offset: int = 0,
                     status: str | None = None, scope: str | None = None,
                     space_id: str | None = None) -> list[dict[str, Any]]:
    limit = min(500, max(1, int(limit)))
    offset = max(0, int(offset))
    where: list[str] = []
    args: list[Any] = []
    if status in ("ok", "error"):
        where.append("status = ?")
        args.append(status)
    if scope:
        where.append("scope = ?")
        args.append(scope)
    if space_id:
        where.append("space_id = ?")
        args.append(space_id)
    clause = f" WHERE {' AND '.join(where)}" if where else ""
    with db.connection(data_root) as conn:
        rows = conn.execute(
            f"SELECT * FROM embed_calls{clause} ORDER BY id DESC LIMIT ? OFFSET ?",
            (*args, limit, offset),
        ).fetchall()
    return [_embed_row(row) for row in rows]


def _window_start(hours: int) -> str:
    moment = datetime.datetime.now().astimezone() - datetime.timedelta(hours=max(1, int(hours)))
    return moment.isoformat(timespec="seconds")


def _stats(conn: Any, table: str, start: str) -> dict[str, Any]:
    row = conn.execute(
        f"SELECT COUNT(*) AS total,"
        f" SUM(CASE WHEN status = 'error' THEN 1 ELSE 0 END) AS errors,"
        f" AVG(duration_ms) AS avg_ms, MAX(ts) AS last_ts"
        f" FROM {table} WHERE ts >= ?",
        (start,),
    ).fetchone()
    total = int(row["total"] or 0)
    errors = int(row["errors"] or 0)
    return {
        "total": total,
        "errors": errors,
        "avgMs": int(row["avg_ms"] or 0),
        "lastTs": row["last_ts"],
    }


def summary(data_root: str, *, hours: int = 24) -> dict[str, Any]:
    hours = min(24 * 30, max(1, int(hours)))
    start = _window_start(hours)
    with db.connection(data_root) as conn:
        llm = _stats(conn, "llm_calls", start)
        embed = _stats(conn, "embed_calls", start)
    return {
        "generatedAt": db.iso_now(),
        "windowHours": hours,
        "llm": llm,
        "embed": embed,
        "inflight": inflight(),
    }


# ---------------------------------------------------------------------------
# 队列快照
# ---------------------------------------------------------------------------


_CRON_CACHE: dict[tuple[str, str], str | None] = {}
_CRON_LOCK = threading.Lock()


def next_cron_run(schedule: str, *, now: datetime.datetime | None = None,
                  horizon_days: int = 8) -> str | None:
    """按 5 段 cron 猜下一次触发（分钟粒度，最长找 8 天）；猜不到返回 None。

    结果按「表达式 + 当前分钟」缓存，避免前端轮询时反复做分钟级搜索。
    """
    from server.core import cron

    text = str(schedule or "").strip()
    if not text:
        return None
    moment = (now or datetime.datetime.now().astimezone()).replace(second=0, microsecond=0) \
        + datetime.timedelta(minutes=1)
    key = (text, moment.strftime("%Y-%m-%dT%H:%M"))
    with _CRON_LOCK:
        if key in _CRON_CACHE:
            return _CRON_CACHE[key]
    found: str | None = None
    for _ in range(60 * 24 * horizon_days):
        try:
            if cron.matches(text, moment):
                found = moment.isoformat(timespec="minutes")
                break
        except Exception:  # noqa: BLE001 - 非法表达式按不可计算处理
            found = None
            break
        moment += datetime.timedelta(minutes=1)
    with _CRON_LOCK:
        if len(_CRON_CACHE) > 512:
            _CRON_CACHE.clear()
        _CRON_CACHE[key] = found
    return found


_QUEUE_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}
_QUEUE_LOCK = threading.Lock()
QUEUE_TTL_SECONDS = 5.0


def queue_snapshot(config: dict[str, Any]) -> dict[str, Any]:
    """后台任务快照：调度器、各空间蒸馏计划、待审批草稿、在途计数。

    结果按 data_root 缓存 5 秒：前端轮询不会反复扫盘。
    """
    import time as _time

    data_root = str(config["data_dir"])
    now_mono = _time.monotonic()
    with _QUEUE_LOCK:
        cached = _QUEUE_CACHE.get(data_root)
        if cached and now_mono - cached[0] < QUEUE_TTL_SECONDS:
            return dict(cached[1])
    snapshot = _build_queue_snapshot(config)
    with _QUEUE_LOCK:
        _QUEUE_CACHE[data_root] = (now_mono, snapshot)
    return dict(snapshot)


def _build_queue_snapshot(config: dict[str, Any]) -> dict[str, Any]:
    from server.repositories import memory_store
    from server.repositories import registry
    from server.jobs import scheduler
    from server.core import settings as space_settings
    from server.repositories import storage

    data_root = str(config["data_dir"])
    now = datetime.datetime.now().astimezone()
    spaces: list[dict[str, Any]] = []
    try:
        listed = registry.list_spaces(data_root, user_id=None, view="all")
    except Exception as error:  # noqa: BLE001
        log.warning("读取空间列表失败：%s", error)
        listed = []
    for space in listed[:100]:
        if space.get("status") != "active":
            continue
        try:
            resolved = space_settings.resolve_space_settings(space, config)
            space_dir = storage.resolve_space_dir(space, data_root)
            distill_cfg = resolved.get("distill") or {}
            drafts = memory_store.list_unpublished(space_dir)
            last_run = None
            with db.connection(data_root) as conn:
                last_run = db.get_meta(conn, f"distill_last:{space['id']}")
        except Exception:  # noqa: BLE001 - 单个空间坏掉不影响整体
            continue
        pending = [item for item in drafts if item.get("reviewStatus") in ("draft", "pending")]
        oldest = min((str(item.get("distilledAt") or "") for item in pending), default="")
        schedule = str(distill_cfg.get("schedule") or "").strip()
        enabled = bool(schedule) and distill_cfg.get("enabled") is not False
        spaces.append({
            "spaceId": space["id"],
            "name": space.get("name"),
            "distillEnabled": enabled,
            "schedule": schedule or None,
            "autoPublishHours": int(distill_cfg.get("autoPublishHours") or 0),
            "lastRun": last_run,
            "nextRun": next_cron_run(schedule, now=now) if enabled else None,
            "pendingDrafts": len(pending),
            "unpublishedDrafts": len(drafts),
            "oldestDraftAt": oldest or None,
        })
    spaces.sort(key=lambda item: (-item["pendingDrafts"], item["nextRun"] or "~"))
    return {
        "generatedAt": db.iso_now(),
        "scheduler": scheduler.state(),
        "inflight": inflight(),
        "spaces": spaces,
    }
