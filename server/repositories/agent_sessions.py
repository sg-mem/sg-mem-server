"""Agent 会话与消息：runtime.db 持久化（按 space + user 隔离）。

管理台 Agent Bot 用：刷新页面、换浏览器后仍能看到对话记录；
消息只存展示所需字段（正文/思考/工具步骤/引用/中断标记），不存 prompt 与完整上下文。
"""

from __future__ import annotations

import datetime
import json
import secrets
import time
from typing import Any

from server.repositories import db


DEFAULT_TITLE = "新对话"
MAX_TITLE_CHARS = 24


def _now() -> str:
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def _new_session_id() -> str:
    return f"ags_{datetime.datetime.now().strftime('%Y%m%d%H%M%S')}_{secrets.token_hex(3)}"


def _title_from(text: str) -> str:
    first = str(text or "").strip().splitlines()
    value = first[0].strip() if first else ""
    return value[:MAX_TITLE_CHARS] or DEFAULT_TITLE


def _session_dict(row: Any) -> dict[str, Any]:
    item = {
        "id": row["id"],
        "title": row["title"],
        "createdAt": row["created_at"],
        "updatedAt": row["updated_at"],
    }
    if "message_count" in row.keys():
        item["messageCount"] = int(row["message_count"] or 0)
    return item


def _like_pattern(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def list_sessions(data_root: str, space_id: str, user_id: str, limit: int = 50,
                  offset: int = 0, query: str | None = None) -> list[dict[str, Any]]:
    limit = max(1, min(200, int(limit)))
    offset = max(0, int(offset))
    where = "s.space_id = ? AND s.user_id = ?"
    args: list[Any] = [space_id, user_id]
    value = str(query or "").strip()
    if value:
        where += " AND s.title LIKE ? ESCAPE '\\'"
        args.append(_like_pattern(value))
    with db.connection(data_root) as conn:
        rows = conn.execute(
            f"""SELECT s.*, (SELECT COUNT(*) FROM agent_messages m WHERE m.session_id = s.id)
                       AS message_count
                FROM agent_sessions s
                WHERE {where}
                ORDER BY s.updated_at DESC, s.id DESC
                LIMIT ? OFFSET ?""",
            (*args, limit, offset),
        ).fetchall()
    return [_session_dict(row) for row in rows]


def count_sessions(data_root: str, space_id: str, user_id: str,
                   query: str | None = None) -> int:
    where = "space_id = ? AND user_id = ?"
    args: list[Any] = [space_id, user_id]
    value = str(query or "").strip()
    if value:
        where += " AND title LIKE ? ESCAPE '\\'"
        args.append(_like_pattern(value))
    with db.connection(data_root) as conn:
        row = conn.execute(f"SELECT COUNT(*) AS n FROM agent_sessions WHERE {where}",
                           args).fetchone()
    return int(row["n"] or 0)


def create_session(data_root: str, space_id: str, user_id: str,
                   title: str = DEFAULT_TITLE) -> dict[str, Any]:
    session_id = _new_session_id()
    now = _now()
    title = str(title or DEFAULT_TITLE).strip()[:MAX_TITLE_CHARS] or DEFAULT_TITLE
    with db.write_tx(data_root) as conn:
        conn.execute(
            "INSERT INTO agent_sessions (id, space_id, user_id, title, created_at, updated_at)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (session_id, space_id, user_id, title, now, now),
        )
    return {"id": session_id, "title": title, "createdAt": now, "updatedAt": now,
            "messageCount": 0}


def get_session(data_root: str, session_id: str, space_id: str,
                user_id: str) -> dict[str, Any] | None:
    with db.connection(data_root) as conn:
        row = conn.execute(
            "SELECT * FROM agent_sessions WHERE id = ? AND space_id = ? AND user_id = ?",
            (session_id, space_id, user_id),
        ).fetchone()
    return _session_dict(row) if row is not None else None


def try_lock_session(data_root: str, session_id: str, space_id: str, user_id: str,
                     ttl_seconds: int = 15 * 60) -> bool:
    """抢占会话的生成锁（跨进程安全）；已被未过期锁占用时返回 False。"""
    now = int(time.time())
    with db.write_tx(data_root) as conn:
        row = conn.execute(
            "SELECT lock_until FROM agent_sessions"
            " WHERE id = ? AND space_id = ? AND user_id = ?",
            (session_id, space_id, user_id),
        ).fetchone()
        if row is None:
            return False
        locked_until = row["lock_until"]
        if isinstance(locked_until, int) and locked_until > now:
            return False
        conn.execute("UPDATE agent_sessions SET lock_until = ? WHERE id = ?",
                     (now + max(1, int(ttl_seconds)), session_id))
    return True


def unlock_session(data_root: str, session_id: str) -> None:
    with db.write_tx(data_root) as conn:
        conn.execute("UPDATE agent_sessions SET lock_until = NULL WHERE id = ?", (session_id,))


def rename_session(data_root: str, session_id: str, space_id: str, user_id: str,
                   title: str) -> dict[str, Any] | None:
    value = str(title or "").strip()[:MAX_TITLE_CHARS]
    if value == "":
        return None
    now = _now()
    with db.write_tx(data_root) as conn:
        changed = conn.execute(
            "UPDATE agent_sessions SET title = ?, updated_at = ?"
            " WHERE id = ? AND space_id = ? AND user_id = ?",
            (value, now, session_id, space_id, user_id),
        ).rowcount
    if not changed:
        return None
    return get_session(data_root, session_id, space_id, user_id)


def delete_session(data_root: str, session_id: str, space_id: str, user_id: str) -> bool:
    with db.write_tx(data_root) as conn:
        changed = conn.execute(
            "DELETE FROM agent_sessions WHERE id = ? AND space_id = ? AND user_id = ?",
            (session_id, space_id, user_id),
        ).rowcount
        if changed:
            conn.execute("DELETE FROM agent_messages WHERE session_id = ?", (session_id,))
    return bool(changed)


def append_message(data_root: str, session_id: str, space_id: str, user_id: str, *,
                   role: str, content: str = "", reasoning: str = "",
                   steps: list[dict[str, Any]] | None = None,
                   citations: list[dict[str, Any]] | None = None,
                   evidence: list[dict[str, Any]] | None = None,
                   note: str | None = None,
                   interrupted: bool = False) -> dict[str, Any] | None:
    """追加一条消息（会话不存在/不属于该用户时返回 None）。"""
    if role not in ("user", "assistant"):
        raise ValueError("role 只能是 user 或 assistant")
    now = _now()
    with db.write_tx(data_root) as conn:
        session = conn.execute(
            "SELECT id, title FROM agent_sessions"
            " WHERE id = ? AND space_id = ? AND user_id = ?",
            (session_id, space_id, user_id),
        ).fetchone()
        if session is None:
            return None
        cursor = conn.execute(
            """INSERT INTO agent_messages
               (session_id, role, content, reasoning, steps_json, citations_json,
                evidence_json, note, interrupted, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (session_id, role, str(content or ""), str(reasoning or ""),
             json.dumps(steps or [], ensure_ascii=False) if steps else None,
             json.dumps(citations or [], ensure_ascii=False) if citations else None,
             json.dumps(evidence or [], ensure_ascii=False) if evidence else None,
             note, 1 if interrupted else 0, now),
        )
        title = session["title"]
        if role == "user" and title == DEFAULT_TITLE:
            title = _title_from(content)
        conn.execute(
            "UPDATE agent_sessions SET title = ?, updated_at = ? WHERE id = ?",
            (title, now, session_id),
        )
    return {"id": int(cursor.lastrowid), "role": role, "content": str(content or ""),
            "reasoning": str(reasoning or ""), "steps": steps or [],
            "citations": citations or [], "evidence": evidence or [], "note": note,
            "interrupted": interrupted, "createdAt": now}


def truncate_messages(data_root: str, session_id: str, space_id: str, user_id: str,
                      keep: int = 0) -> int:
    """保留前 ``keep`` 条消息，删掉后面的（编辑/重新生成前回滚对话）。"""
    keep = max(0, int(keep))
    now = _now()
    with db.write_tx(data_root) as conn:
        owned = conn.execute(
            "SELECT 1 FROM agent_sessions WHERE id = ? AND space_id = ? AND user_id = ?",
            (session_id, space_id, user_id),
        ).fetchone()
        if owned is None:
            return 0
        rows = conn.execute(
            "SELECT id FROM agent_messages WHERE session_id = ? ORDER BY id ASC",
            (session_id,),
        ).fetchall()
        doomed = [row["id"] for row in rows[keep:]]
        for message_id in doomed:
            conn.execute("DELETE FROM agent_messages WHERE id = ?", (message_id,))
        conn.execute("UPDATE agent_sessions SET updated_at = ? WHERE id = ?", (now, session_id))
    return len(doomed)


def last_message_role(data_root: str, session_id: str) -> str | None:
    with db.connection(data_root) as conn:
        row = conn.execute(
            "SELECT role FROM agent_messages WHERE session_id = ? ORDER BY id DESC LIMIT 1",
            (session_id,),
        ).fetchone()
    return str(row["role"]) if row is not None else None


def list_messages(data_root: str, session_id: str, space_id: str,
                  user_id: str) -> list[dict[str, Any]]:
    with db.connection(data_root) as conn:
        owned = conn.execute(
            "SELECT 1 FROM agent_sessions WHERE id = ? AND space_id = ? AND user_id = ?",
            (session_id, space_id, user_id),
        ).fetchone()
        if owned is None:
            return []
        rows = conn.execute(
            "SELECT * FROM agent_messages WHERE session_id = ? ORDER BY id ASC",
            (session_id,),
        ).fetchall()
    return [_message_dict(row) for row in rows]


def _message_dict(row: Any) -> dict[str, Any]:
    def _load(raw: Any) -> list[dict[str, Any]]:
        if not raw:
            return []
        try:
            parsed = json.loads(raw)
        except (TypeError, json.JSONDecodeError):
            return []
        return parsed if isinstance(parsed, list) else []

    return {
        "id": int(row["id"]),
        "role": row["role"],
        "content": row["content"] or "",
        "reasoning": row["reasoning"] or "",
        "steps": _load(row["steps_json"]),
        "citations": _load(row["citations_json"]),
        "evidence": _load(row["evidence_json"]),
        "note": row["note"],
        "interrupted": bool(row["interrupted"]),
        "createdAt": row["created_at"],
    }
