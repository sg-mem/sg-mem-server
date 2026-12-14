"""审计事件写入/查询与整体计数。"""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from server.repositories import db

from .common import iso_now


def audit(data_root: str, *, actor_kind: str, action: str,
          actor_user_id: str | None = None, api_key_id: str | None = None,
          space_id: str | None = None, target: str | None = None,
          detail: dict[str, Any] | None = None,
          request_id: str | None = None) -> None:
    try:
        with db.write_tx(data_root) as conn:
            conn.execute(
                "INSERT INTO audit_events(ts, actor_kind, actor_user_id, api_key_id, space_id, "
                "action, target, detail_json, request_id) VALUES(?,?,?,?,?,?,?,?,?)",
                (iso_now(), actor_kind, actor_user_id, api_key_id, space_id, action, target,
                 json.dumps(detail, ensure_ascii=False) if detail else None, request_id))
    except sqlite3.DatabaseError:
        # 审计失败不阻断主流程。
        pass


def list_audit(data_root: str, *, limit: int = 100, space_id: str | None = None) -> list[dict[str, Any]]:
    limit = min(500, max(1, int(limit or 100)))
    with db.connection(data_root) as conn:
        if space_id:
            rows = conn.execute("SELECT * FROM audit_events WHERE space_id = ? ORDER BY id DESC LIMIT ?",
                                (space_id, limit)).fetchall()
        else:
            rows = conn.execute("SELECT * FROM audit_events ORDER BY id DESC LIMIT ?",
                                (limit,)).fetchall()
        result = []
        for row in rows:
            detail = None
            if row["detail_json"]:
                try:
                    detail = json.loads(row["detail_json"])
                except json.JSONDecodeError:
                    detail = None
            result.append({
                "id": row["id"], "ts": row["ts"], "actorKind": row["actor_kind"],
                "actorUserId": row["actor_user_id"], "apiKeyId": row["api_key_id"],
                "spaceId": row["space_id"], "action": row["action"],
                "target": row["target"], "detail": detail, "requestId": row["request_id"],
            })
        return result


def stats(data_root: str) -> dict[str, Any]:
    with db.connection(data_root) as conn:
        counts = {
            "users": conn.execute("SELECT COUNT(*) AS n FROM users").fetchone()["n"],
            "spaces": conn.execute("SELECT COUNT(*) AS n FROM spaces WHERE status <> 'trashed'").fetchone()["n"],
            "trashedSpaces": conn.execute("SELECT COUNT(*) AS n FROM spaces WHERE status = 'trashed'").fetchone()["n"],
            "keys": conn.execute("SELECT COUNT(*) AS n FROM api_keys WHERE status = 'active'").fetchone()["n"],
            "members": conn.execute("SELECT COUNT(*) AS n FROM space_members").fetchone()["n"],
        }
    return counts
