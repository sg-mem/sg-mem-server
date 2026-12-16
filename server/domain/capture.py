"""对话自动捕获：客户端在 turn/end 上报，服务端脱敏后落 JSONL。

存储（v2，2026-12 起）：

``<space>/user/<uid>/captures/<server_id>/<YYYY>/<MM>/<DD>/<agent>/<session>.jsonl``

- 一行一条轮次记录（``sgm.capture/v2``）；同目录同名 ``.meta.json`` 是文件级元数据。
- 日期按 ``occurredAt``（轮次发生时间）在服务端时区分区；缺省回退 ``receivedAt``。
- ``server`` / ``agent`` / ``session`` 用路径段 slug 表达，原始值完整写在记录里。
- 不读旧版 ``captures/YYYY-MM-DD.jsonl``（封闭开发，不做双读兼容）。

记录结构见 ``docs/capture.md``。捕获不依赖 LLM；``capture.autoDistill=true`` 时
捕获成功后可选蒸馏，失败只写 note，不影响捕获本身。
"""

from __future__ import annotations

import datetime
import hashlib
import json
import os
import re
import threading
import uuid
from typing import Any, Iterator

try:  # Unix 平台用 flock 做跨进程写锁；其他平台降级为进程内锁。
    import fcntl
except ImportError:  # pragma: no cover - 非 Unix 平台
    fcntl = None

from server.core import redact
from server.domain import distill
from server.domain import scope as scope_utils


SCHEMA_RECORD = "sgm.capture/v2"
SCHEMA_FILE = "sgm.capture.file/v2"
DEFAULT_MAX_CHARS = 4000
DEFAULT_SERVER_ID = "unknown-server"
DEFAULT_AGENT_NAME = "unknown-agent"
DEFAULT_SESSION_SLUG = "unknown-session"

_SEGMENT_RE = re.compile(r"[^a-zA-Z0-9.-]+")
_MAX_SEGMENT = 64
_DAY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

# 这些 payload 字段已经被结构化记录消费；其余未知键统一留在 record.metadata。
_KNOWN_PAYLOAD_KEYS = frozenset({
    "sessionId", "turn", "cwd", "title", "source", "pwd", "project_id", "projectId",
    "project_hint", "server", "occurredAt", "occurred_at", "agent", "client", "model",
    "turnMeta", "turn_meta", "messages", "captureMode", "capture", "sessionCreatedAt",
    "metadata", "hostname", "platform",
})

_LOCKS: dict[str, threading.Lock] = {}
_LOCKS_GUARD = threading.Lock()


def iso_now() -> str:
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def _local_tz() -> datetime.tzinfo:
    return datetime.datetime.now().astimezone().tzinfo or datetime.timezone.utc


def _as_iso(value: Any, *, default: str | None = None) -> str | None:
    """把 ms 时间戳 / ISO 字符串归一成服务端本地时区的 ISO 字符串。"""
    if value is None or value == "":
        return default
    if isinstance(value, datetime.datetime):
        parsed = value
    elif isinstance(value, (int, float)) and not isinstance(value, bool):
        numeric = float(value)
        if abs(numeric) > 1e11:  # 毫秒
            numeric /= 1000.0
        try:
            parsed = datetime.datetime.fromtimestamp(numeric, tz=datetime.timezone.utc)
        except (OverflowError, OSError, ValueError):
            return default
    elif isinstance(value, str):
        text = value.strip()
        if text == "":
            return default
        try:
            parsed = datetime.datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            return default
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=_local_tz())
    else:
        return default
    return parsed.astimezone(_local_tz()).isoformat(timespec="seconds")


def _as_int(value: Any, default: int = 0) -> int:
    if isinstance(value, bool):
        return default
    if isinstance(value, (int, float)):
        try:
            return int(value)
        except (OverflowError, ValueError):
            return default
    if isinstance(value, str) and value.strip() != "":
        try:
            return int(float(value.strip()))
        except ValueError:
            return default
    return default


def _as_number(value: Any) -> int | float | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return value
    if isinstance(value, str) and value.strip() != "":
        try:
            number = float(value.strip())
        except ValueError:
            return None
        return int(number) if number.is_integer() else number
    return None


def slug_segment(raw: Any, fallback: str) -> str:
    """把身份值变成安全的单段路径名（不含 ``_``，便于阅读与防撞）。"""
    text = str(raw or "").strip()
    if text == "":
        return fallback
    candidate = _SEGMENT_RE.sub("-", text.lower()).strip("-.")
    changed = candidate != text or len(candidate) > _MAX_SEGMENT
    if candidate == "":
        candidate = fallback
        changed = True
    if changed:
        digest = hashlib.sha256(text.encode("utf-8")).hexdigest()[:8]
        room = max(1, _MAX_SEGMENT - len(digest) - 1)
        candidate = candidate[:room].rstrip("-.") or fallback
        candidate = f"{candidate}-{digest}"
    if candidate in {"", ".", ".."}:
        return fallback
    return candidate


def captures_dir(space_dir: str, user_id: str) -> str:
    return os.path.join(space_dir, "user", str(user_id), "captures")


def _date_parts(day: str) -> tuple[str, str, str]:
    text = str(day or "").strip()
    if not _DAY_RE.match(text):
        raise ValueError("day 必须是 YYYY-MM-DD")
    datetime.date.fromisoformat(text)  # 校验真实日期
    return text[0:4], text[5:7], text[8:10]


def capture_file_path(space_dir: str, user_id: str, *, server_id: str, day: str,
                      agent_slug: str, session_slug: str) -> str:
    year, month, date = _date_parts(day)
    return os.path.join(captures_dir(space_dir, user_id), server_id, year, month, date,
                        agent_slug, f"{session_slug}.jsonl")


def capture_meta_path(jsonl_path: str) -> str:
    if jsonl_path.endswith(".jsonl"):
        return jsonl_path[:-6] + ".meta.json"
    return jsonl_path + ".meta.json"


def _relative_to_space(space_dir: str, path: str) -> str:
    return os.path.relpath(path, space_dir).replace(os.sep, "/")


def _server_info(payload: dict, raw_client: dict) -> dict:
    raw = str(payload.get("server") or "").strip() or DEFAULT_SERVER_ID
    info: dict[str, Any] = {"id": raw}
    hostname = raw_client.get("hostname") or payload.get("hostname")
    platform = raw_client.get("platform") or payload.get("platform")
    if isinstance(hostname, str) and hostname.strip():
        info["hostname"] = hostname.strip()
    if isinstance(platform, str) and platform.strip():
        info["platform"] = platform.strip()
    return info


def _client_of(payload: dict) -> dict:
    raw = payload.get("client") if isinstance(payload.get("client"), dict) else {}
    result: dict[str, Any] = {}
    for key in ("name", "version", "host", "hostVersion"):
        value = raw.get(key)
        if isinstance(value, str) and value.strip():
            result[key] = value.strip()
        elif isinstance(value, (int, float)) and not isinstance(value, bool):
            result[key] = value
    return result


def _agent_of(payload: dict, session_id: str, source: str) -> dict:
    raw = payload.get("agent") if isinstance(payload.get("agent"), dict) else {}
    known = {"id", "name", "preset", "kind", "origin", "parentSessionId", "delegationDepth", "source"}
    result: dict[str, Any] = {key: value for key, value in raw.items() if key not in known}
    agent_id = str(raw.get("id") or "").strip() or session_id
    preset = str(raw.get("preset") or "").strip()
    name = str(raw.get("name") or "").strip() or preset or source or DEFAULT_AGENT_NAME
    kind = str(raw.get("kind") or raw.get("origin") or "primary").strip() or "primary"
    origin = raw.get("origin")
    parent = raw.get("parentSessionId")
    result.update({
        "id": agent_id,
        "name": name,
        "preset": preset,
        "kind": kind,
        "origin": origin if isinstance(origin, str) and origin else None,
        "parentSessionId": parent if isinstance(parent, str) and parent else None,
        "delegationDepth": max(0, _as_int(raw.get("delegationDepth"), 0)),
        "source": source,
    })
    return result


def _session_of(payload: dict, session_id: str, messages: list[dict], received_at: str) -> dict:
    raw_title = str(payload.get("title") or "").strip()
    title_source = "client"
    title = raw_title
    if title == "":
        for message in messages:
            if message.get("role") == "user" and str(message.get("content") or "").strip():
                title = " ".join(str(message["content"]).split())[:24]
                title_source = "first_user_message"
                break
    if title == "":
        title_source = "empty"
    scope_info = scope_utils.from_payload(payload)
    created_at = _as_iso(payload.get("sessionCreatedAt"))
    raw_turn = payload.get("turn")
    turn_number = raw_turn if isinstance(raw_turn, (int, float)) and not isinstance(raw_turn, bool) else None
    return {
        "id": session_id,
        "title": title,
        "titleSource": title_source,
        "createdAt": created_at,
        "turn": int(turn_number) if turn_number is not None else None,
        "cwd": str(payload.get("cwd") or ""),
        "pwd": str(scope_info.get("pwd") or payload.get("pwd") or ""),
        "projectId": str(scope_info.get("projectId") or ""),
    }


def _model_of(payload: dict) -> dict:
    raw = payload.get("model")
    if not isinstance(raw, dict):
        return {}
    result = {}
    for key in ("provider", "model", "reasoningEffort"):
        value = raw.get(key)
        if isinstance(value, str) and value.strip():
            result[key] = value.strip()
    return result


def _turn_of(payload: dict, occurred_at: str) -> dict:
    raw = payload.get("turnMeta")
    if not isinstance(raw, dict):
        raw = payload.get("turn_meta")
    result: dict[str, Any] = {"startedAt": occurred_at}
    if isinstance(raw, dict):
        started = _as_iso(raw.get("startedAt") or raw.get("started_at"))
        if started:
            result["startedAt"] = started
        ended = _as_iso(raw.get("endedAt") or raw.get("ended_at"))
        if ended:
            result["endedAt"] = ended
        duration = _as_number(raw.get("durationMs") if raw.get("durationMs") is not None
                              else raw.get("duration_ms"))
        if duration is not None:
            result["durationMs"] = int(duration)
        steps = raw.get("steps")
        if isinstance(steps, (int, float)) and not isinstance(steps, bool):
            result["steps"] = max(0, int(steps))
        reason = raw.get("reason")
        if isinstance(reason, dict):
            reason = reason.get("kind") or reason.get("reason")
        if isinstance(reason, str) and reason.strip():
            result["reason"] = reason.strip()
        interrupted = raw.get("interrupted")
        if isinstance(interrupted, bool):
            result["interrupted"] = interrupted
        usage = raw.get("usage")
        if isinstance(usage, dict):
            clean_usage = {}
            for key, value in usage.items():
                number = _as_number(value)
                if number is not None and isinstance(key, str):
                    clean_usage[key] = number
            if clean_usage:
                result["usage"] = clean_usage
    return result


def _estimate_tokens(text: str) -> int:
    if not text:
        return 0
    cjk = sum(1 for char in text if "\u4e00" <= char <= "\u9fff")
    other = len(text) - cjk
    return cjk + (other + 3) // 4


def _metadata_of(payload: dict) -> dict:
    metadata = payload.get("metadata") if isinstance(payload.get("metadata"), dict) else {}
    result: dict[str, Any] = dict(metadata)
    for key, value in payload.items():
        if key in _KNOWN_PAYLOAD_KEYS or key == "metadata":
            continue
        result[str(key)] = value
    return result


def _lock_for(path: str) -> threading.Lock:
    with _LOCKS_GUARD:
        lock = _LOCKS.get(path)
        if lock is None:
            lock = threading.Lock()
            _LOCKS[path] = lock
        return lock


def _iter_jsonl(path: str) -> Iterator[dict]:
    try:
        with open(path, "r", encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    record = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if isinstance(record, dict):
                    yield record
    except OSError:
        return


def _read_meta_file(path: str) -> dict | None:
    try:
        with open(path, "r", encoding="utf-8") as handle:
            meta = json.load(handle)
    except (OSError, json.JSONDecodeError):
        return None
    return meta if isinstance(meta, dict) else None


def _meta_aggregate(records: list[dict], jsonl_path: str, *, day: str) -> dict:
    turns = 0
    message_count = 0
    chars = 0
    tokens = 0
    turns_by_reason: dict[str, int] = {}
    redacted: dict[str, int] = {}
    first_occurred = ""
    last_occurred = ""
    created_at = ""
    updated_at = ""
    agent: dict = {}
    session: dict = {}
    client: dict = {}
    server_id = ""
    for record in records:
        turns += 1
        stats = record.get("stats") if isinstance(record.get("stats"), dict) else {}
        message_count += _as_int(stats.get("messages"), 0)
        chars += _as_int(stats.get("chars"), 0)
        tokens += _as_int(stats.get("estimatedTokens"), 0)
        turn = record.get("turn") if isinstance(record.get("turn"), dict) else {}
        reason = str(turn.get("reason") or "").strip()
        if reason:
            turns_by_reason[reason] = turns_by_reason.get(reason, 0) + 1
        for kind, count in (stats.get("redacted") or {}).items():
            redacted[str(kind)] = redacted.get(str(kind), 0) + _as_int(count, 0)
        occurred = str(record.get("occurredAt") or "")
        if occurred and (first_occurred == "" or occurred < first_occurred):
            first_occurred = occurred
        if occurred and occurred > last_occurred:
            last_occurred = occurred
        received = str(record.get("receivedAt") or "")
        if received and (created_at == "" or received < created_at):
            created_at = received
        if received and received > updated_at:
            updated_at = received
        if isinstance(record.get("agent"), dict):
            agent = record["agent"]
        if isinstance(record.get("session"), dict):
            session = record["session"]
        if isinstance(record.get("client"), dict):
            client = record["client"]
        if isinstance(record.get("server"), dict):
            server_id = str(record["server"].get("id") or server_id)
    try:
        size = os.path.getsize(jsonl_path)
    except OSError:
        size = 0
    meta = {
        "schema": SCHEMA_FILE,
        "file": os.path.basename(jsonl_path),
        "serverId": server_id,
        "day": day,
        "agent": agent,
        "session": session,
        "client": client,
        "createdAt": created_at,
        "updatedAt": updated_at,
        "firstOccurredAt": first_occurred,
        "lastOccurredAt": last_occurred,
        "turns": turns,
        "messages": message_count,
        "chars": chars,
        "estimatedTokens": tokens,
        "turnsByReason": turns_by_reason,
        "redacted": redacted,
        "bytes": size,
    }
    return meta


def _write_meta_atomic(path: str, meta: dict) -> None:
    tmp = f"{path}.tmp.{os.getpid()}.{threading.get_ident()}"
    try:
        with open(tmp, "w", encoding="utf-8") as handle:
            json.dump(meta, handle, ensure_ascii=False)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            try:
                os.unlink(tmp)
            except OSError:
                pass


def _rebuild_meta(jsonl_path: str, *, day: str) -> dict:
    records = list(_iter_jsonl(jsonl_path))
    meta = _meta_aggregate(records, jsonl_path, day=day)
    _write_meta_atomic(capture_meta_path(jsonl_path), meta)
    return meta


def read_capture_meta(jsonl_path: str, *, day: str | None = None) -> dict | None:
    """读文件级 meta；缺失/过期（bytes 对不上）时从 JSONL 重建。"""
    if not os.path.exists(jsonl_path):
        return None
    meta = _read_meta_file(capture_meta_path(jsonl_path))
    try:
        size = os.path.getsize(jsonl_path)
    except OSError:
        return None
    if meta is not None and meta.get("schema") == SCHEMA_FILE and meta.get("bytes") == size:
        return meta
    if day is None:
        parts = os.path.normpath(jsonl_path).split(os.sep)
        day = "-".join(parts[-5:-2]) if len(parts) >= 5 else ""
    return _rebuild_meta(jsonl_path, day=day)


def store_capture(space_dir: str, user_id: str, payload: dict,
                  capture_config: dict | None = None, llm_config: dict | None = None,
                  *, author_name: str | None = None, space_id: str | None = None) -> dict:
    """校验 + 脱敏 + 落盘（JSONL + meta）；返回 ``{ok, stored, path, metaPath, recordId, redacted}``。"""
    capture_config = capture_config or {}
    if capture_config.get("enabled") is False:
        return {"ok": False, "stored": 0, "note": "捕获已关闭（capture.enabled=false）"}
    session_id = str(payload.get("sessionId") or "").strip()
    if session_id == "":
        return {"ok": False, "stored": 0, "note": "sessionId 不能为空"}
    raw_messages = payload.get("messages")
    if not isinstance(raw_messages, list) or not raw_messages:
        return {"ok": True, "stored": 0, "note": "没有可捕获的消息"}

    max_chars = _as_int(capture_config.get("maxMessageChars"), DEFAULT_MAX_CHARS)
    if max_chars <= 0:
        max_chars = DEFAULT_MAX_CHARS
    messages, kinds, redacted_counts = redact.redact_messages(raw_messages, max_chars)
    if not messages:
        return {"ok": True, "stored": 0, "note": "脱敏后没有可存储的消息"}

    received_at = iso_now()
    raw_occurred = payload.get("occurredAt") or payload.get("occurred_at")
    occurred_at = _as_iso(raw_occurred, default=received_at) or received_at
    day = occurred_at[:10]

    source = str(payload.get("source") or "").strip() or "dsh"
    agent = _agent_of(payload, session_id, source)
    agent_slug = slug_segment(agent.get("name") or agent.get("id"), DEFAULT_AGENT_NAME)
    session_slug = slug_segment(session_id, DEFAULT_SESSION_SLUG)
    server_info = _server_info(payload, payload.get("client") if isinstance(payload.get("client"), dict) else {})
    server_id = str(server_info["id"])
    server_slug = slug_segment(server_id, DEFAULT_SERVER_ID)
    session = _session_of(payload, session_id, messages, received_at)

    for message in messages:
        raw_time = message.get("time")
        if raw_time is not None:
            message["time"] = _as_iso(raw_time, default=str(raw_time))
        if "id" not in message and message.get("seq") is not None:
            message["id"] = f"seq:{message['seq']}"

    stats = {
        "messages": len(messages),
        "chars": sum(len(str(message.get("content") or "")) for message in messages),
        "estimatedTokens": sum(_estimate_tokens(str(message.get("content") or "")) for message in messages),
        "redacted": redacted_counts,
    }
    turn = _turn_of(payload, occurred_at)
    record = {
        "schema": SCHEMA_RECORD,
        "recordId": f"cap_{uuid.uuid4().hex}",
        "receivedAt": received_at,
        "occurredAt": occurred_at,
        "day": day,
        "author": str(user_id),
        "server": server_info,
        "agent": agent,
        "session": session,
        "client": _client_of(payload),
        "model": _model_of(payload),
        "turn": turn,
        "messages": messages,
        "stats": stats,
        "redacted": kinds,
        "source": source,
        "capture": {
            "mode": str(payload.get("captureMode") or "").strip() or "auto",
            "maxMessageChars": max_chars,
            "redaction": "server",
        },
    }
    if author_name:
        record["authorName"] = str(author_name)
    if space_id:
        record["spaceId"] = str(space_id)
    metadata = _metadata_of(payload)
    if metadata:
        record["metadata"] = metadata

    path = capture_file_path(space_dir, user_id, server_id=server_slug, day=day,
                             agent_slug=agent_slug, session_slug=session_slug)
    meta_path = capture_meta_path(path)
    directory = os.path.dirname(path)
    size_before = 0
    try:
        size_before = os.path.getsize(path)
    except OSError:
        pass

    lock = _lock_for(path)
    with lock:
        os.makedirs(directory, exist_ok=True)
        old_meta = _read_meta_file(meta_path)
        if (old_meta is None or old_meta.get("schema") != SCHEMA_FILE
                or old_meta.get("bytes") != size_before):
            old_meta = None
        lock_path = os.path.join(directory, f".{os.path.basename(path)}.lock")
        lock_handle = open(lock_path, "a+", encoding="utf-8")
        try:
            if fcntl is not None:
                fcntl.flock(lock_handle.fileno(), fcntl.LOCK_EX)
            try:
                with open(path, "a", encoding="utf-8") as handle:
                    handle.write(json.dumps(record, ensure_ascii=False) + "\n")
                    handle.flush()
                    os.fsync(handle.fileno())
                if old_meta is not None:
                    meta = _meta_aggregate(list(_iter_jsonl(path)), path, day=day)
                    _write_meta_atomic(meta_path, meta)
                else:
                    _rebuild_meta(path, day=day)
            finally:
                if fcntl is not None:
                    try:
                        fcntl.flock(lock_handle.fileno(), fcntl.LOCK_UN)
                    except OSError:
                        pass
        finally:
            lock_handle.close()

    note = None
    if kinds:
        note = f"已脱敏 {', '.join(kinds)}"
    result = {
        "ok": True,
        "stored": len(messages),
        "path": _relative_to_space(space_dir, path),
        "metaPath": _relative_to_space(space_dir, meta_path),
        "recordId": record["recordId"],
        "redacted": kinds,
        "projectId": session.get("projectId") or None,
        "scope": scope_utils.from_payload(payload),
    }

    if capture_config.get("autoDistill") is True:
        transcript = "\n".join(f"{message['role']}: {message['content']}" for message in messages)
        try:
            distilled = distill.distill(transcript, {**(llm_config or {}), "space_dir": space_dir,
                                                     "author": user_id, "authorName": author_name,
                                                     "layer": "self"},
                                        source=f"capture:{session_id}")
            result["distilled"] = distilled.get("written") or []
            if distilled.get("note"):
                note = "；".join(filter(None, [note, distilled["note"]]))
        except Exception as error:  # noqa: BLE001 - 自动蒸馏失败不影响捕获
            note = "；".join(filter(None, [note, f"自动蒸馏失败：{error}"]))
    if note:
        result["note"] = note
    return result


def iter_capture_files(space_dir: str, user_ids: list[str], *, day: str | None = None,
                       server: str | None = None, agent: str | None = None,
                       session_id: str | None = None,
                       recent_days: int | None = None) -> list[tuple[str, dict]]:
    """按新层级遍历捕获文件，返回 ``[(jsonl_path, meta), ...]``（新→旧）。"""
    wanted_day = str(day or "").strip() or None
    if wanted_day and not _DAY_RE.match(wanted_day):
        return []
    wanted_server = str(server or "").strip() or None
    wanted_agent = str(agent or "").strip() or None
    wanted_session = str(session_id or "").strip() or None
    wanted_server_slug = (slug_segment(wanted_server, DEFAULT_SERVER_ID)
                          if wanted_server else None)
    wanted_session_slug = (slug_segment(wanted_session, DEFAULT_SESSION_SLUG)
                           if wanted_session else None)

    found: list[tuple[str, dict]] = []
    for user_id in user_ids:
        base = captures_dir(space_dir, user_id)
        try:
            server_dirs = sorted(name for name in os.listdir(base)
                                 if os.path.isdir(os.path.join(base, name)))
        except FileNotFoundError:
            continue
        for server_dir in server_dirs:
            if wanted_server_slug is not None and server_dir != wanted_server_slug:
                continue
            server_root = os.path.join(base, server_dir)
            for year in sorted(os.listdir(server_root)):
                if not re.fullmatch(r"\d{4}", year):
                    continue
                year_root = os.path.join(server_root, year)
                if not os.path.isdir(year_root):
                    continue
                for month in sorted(os.listdir(year_root)):
                    if not re.fullmatch(r"\d{2}", month):
                        continue
                    month_root = os.path.join(year_root, month)
                    if not os.path.isdir(month_root):
                        continue
                    for date_dir in sorted(os.listdir(month_root)):
                        if not re.fullmatch(r"\d{2}", date_dir):
                            continue
                        date_str = f"{year}-{month}-{date_dir}"
                        if wanted_day and date_str != wanted_day:
                            continue
                        day_root = os.path.join(month_root, date_dir)
                        if not os.path.isdir(day_root):
                            continue
                        try:
                            agent_dirs = sorted(os.listdir(day_root))
                        except OSError:
                            continue
                        for agent_dir in agent_dirs:
                            agent_root = os.path.join(day_root, agent_dir)
                            if not os.path.isdir(agent_root):
                                continue
                            try:
                                names = sorted(os.listdir(agent_root))
                            except OSError:
                                continue
                            for name in names:
                                if not name.endswith(".jsonl") or name.startswith("."):
                                    continue
                                if wanted_session_slug is not None and name[:-6] != wanted_session_slug:
                                    continue
                                path = os.path.join(agent_root, name)
                                meta = read_capture_meta(path, day=date_str)
                                if meta is None:
                                    continue
                                if wanted_server and str(meta.get("serverId") or "") != wanted_server:
                                    continue
                                if wanted_agent:
                                    meta_agent = meta.get("agent") if isinstance(meta.get("agent"), dict) else {}
                                    candidates = {str(meta_agent.get("id") or ""),
                                                  str(meta_agent.get("name") or ""),
                                                  str(meta_agent.get("preset") or ""),
                                                  agent_dir}
                                    if wanted_agent not in candidates:
                                        continue
                                if wanted_session:
                                    meta_session = meta.get("session") if isinstance(meta.get("session"), dict) else {}
                                    if str(meta_session.get("id") or "") != wanted_session:
                                        continue
                                found.append((path, meta))

    found.sort(key=lambda item: (str(item[1].get("day") or ""),
                                 str(item[1].get("updatedAt") or ""),
                                 item[0]), reverse=True)
    if recent_days is not None and recent_days > 0:
        days = []
        for _, meta in found:
            day_value = str(meta.get("day") or "")
            if day_value and day_value not in days:
                days.append(day_value)
            if len(days) >= recent_days:
                break
        keep = set(days)
        found = [item for item in found if str(item[1].get("day") or "") in keep]
    return found


def list_captures(space_dir: str, user_ids: list[str], *, day: str | None = None,
                  server: str | None = None, agent: str | None = None,
                  session_id: str | None = None,
                  limit: int = 50, max_chars: int = 4000) -> list[dict]:
    """按用户/日期/server/agent/session 读捕获原文（最近优先）。"""
    limit = max(1, min(200, int(limit)))
    rows: list[dict] = []
    files = iter_capture_files(space_dir, user_ids, day=day, server=server,
                               agent=agent, session_id=session_id)
    for path, meta in files:
        if len(rows) >= limit:
            break
        for line in reversed(list(_iter_jsonl(path))):
            if len(rows) >= limit:
                break
            messages = []
            for message in line.get("messages") or []:
                if not isinstance(message, dict):
                    continue
                content = str(message.get("content") or "")
                item = {
                    "role": message.get("role") or "user",
                    "content": content[:max_chars],
                }
                if message.get("time") is not None:
                    item["time"] = message.get("time")
                if message.get("id") is not None:
                    item["id"] = message.get("id")
                if message.get("seq") is not None:
                    item["seq"] = message.get("seq")
                if message.get("chars") is not None:
                    item["chars"] = message.get("chars")
                if message.get("sha256") is not None:
                    item["sha256"] = message.get("sha256")
                if message.get("truncated") is not None or len(content) > max_chars:
                    item["truncated"] = bool(message.get("truncated")) or len(content) > max_chars
                messages.append(item)
            session = line.get("session") if isinstance(line.get("session"), dict) else {}
            turn = line.get("turn") if isinstance(line.get("turn"), dict) else {}
            server_obj = line.get("server") if isinstance(line.get("server"), dict) else {}
            rows.append({
                "user": user_ids[0] if len(user_ids) == 1 else str(line.get("author") or ""),
                "day": str(line.get("day") or meta.get("day") or ""),
                "sessionId": session.get("id"),
                "turn": session.get("turn"),
                "title": session.get("title") or "",
                "cwd": session.get("cwd") or "",
                "pwd": session.get("pwd") or "",
                "projectId": session.get("projectId") or "",
                "source": str(line.get("source") or ""),
                "receivedAt": line.get("receivedAt"),
                "occurredAt": line.get("occurredAt"),
                "serverId": str(server_obj.get("id") or meta.get("serverId") or ""),
                "agent": line.get("agent") if isinstance(line.get("agent"), dict) else meta.get("agent"),
                "session": session,
                "client": line.get("client") if isinstance(line.get("client"), dict) else {},
                "model": line.get("model") if isinstance(line.get("model"), dict) else {},
                "turnMeta": turn,
                "stats": line.get("stats") if isinstance(line.get("stats"), dict) else {},
                "redacted": line.get("redacted") or [],
                "metadata": line.get("metadata") if isinstance(line.get("metadata"), dict) else {},
                "path": _relative_to_space(space_dir, path),
                "messages": messages,
            })
    rows.sort(key=lambda item: (str(item.get("occurredAt") or ""),
                                str(item.get("receivedAt") or "")), reverse=True)
    return rows


def count_captures(space_dir: str, user_ids: list[str] | None = None) -> dict:
    """统计可见成员的捕获轮次/文件数（health、CLI 与管理台用）。"""
    if user_ids is None:
        user_ids = []
        directory = os.path.join(space_dir, "user")
        try:
            user_ids = sorted(name for name in os.listdir(directory)
                              if os.path.isdir(os.path.join(directory, name)))
        except FileNotFoundError:
            return {"lines": 0, "files": 0, "turns": 0, "messages": 0,
                    "servers": 0, "agents": 0}
    total_turns = 0
    total_messages = 0
    files = 0
    servers: set[str] = set()
    agents: set[str] = set()
    for path, meta in iter_capture_files(space_dir, user_ids):
        files += 1
        total_turns += _as_int(meta.get("turns"), 0)
        total_messages += _as_int(meta.get("messages"), 0)
        if meta.get("serverId"):
            servers.add(str(meta["serverId"]))
        meta_agent = meta.get("agent") if isinstance(meta.get("agent"), dict) else {}
        if meta_agent.get("id") or meta_agent.get("name"):
            agents.add(str(meta_agent.get("id") or meta_agent.get("name")))
    return {"lines": total_turns, "files": files, "turns": total_turns,
            "messages": total_messages, "servers": len(servers), "agents": len(agents)}
