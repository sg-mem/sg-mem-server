"""技能使用信号：recall/read 计数、近 N 天统计与过期清理。

只存运行指标，不进审计；丢失不影响技能正确性。
"""

from __future__ import annotations

import datetime
from typing import Any

from server.repositories import db


def record_usage(data_root: str, *, space_id: str, layer: str, skill_name: str,
                 skill_owner_id: str, version: int, event: str,
                 user_id: str | None = None, api_key_id: str | None = None,
                 surface: str | None = None) -> None:
    if event not in ("recall", "read"):
        raise ValueError(f"未知使用事件：{event}")
    try:
        with db.write_tx(data_root) as conn:
            conn.execute(
                "INSERT INTO skill_usage(ts, space_id, layer, skill_name, skill_owner_id, "
                "version, event, user_id, api_key_id, surface) VALUES(?,?,?,?,?,?,?,?,?,?)",
                (db.iso_now(), space_id, layer, skill_name, skill_owner_id or "",
                 int(version or 0), event, user_id, api_key_id, surface))
    except Exception:  # noqa: BLE001 - 指标失败不阻断主流程
        pass


def usage_stats(data_root: str, *, space_id: str, layer: str, skill_name: str,
                skill_owner_id: str = "", days: int = 30) -> dict[str, Any]:
    since = (datetime.datetime.now().astimezone()
             - datetime.timedelta(days=max(1, int(days)))).isoformat(timespec="seconds")
    with db.connection(data_root) as conn:
        rows = conn.execute(
            "SELECT event, COUNT(*) AS n, MAX(ts) AS last FROM skill_usage "
            "WHERE space_id=? AND layer=? AND skill_name=? AND skill_owner_id=? AND ts>=? "
            "GROUP BY event",
            (space_id, layer, skill_name, skill_owner_id or "", since)).fetchall()
    counts = {str(row["event"]): int(row["n"]) for row in rows}
    last = {str(row["event"]): row["last"] for row in rows}
    return {
        "days": int(days),
        "recalls": counts.get("recall", 0),
        "reads": counts.get("read", 0),
        "lastRecallAt": last.get("recall"),
        "lastReadAt": last.get("read"),
    }


def cleanup_usage(data_root: str, days: int = 180) -> int:
    cutoff = (datetime.datetime.now().astimezone()
              - datetime.timedelta(days=max(1, int(days)))).isoformat(timespec="seconds")
    with db.write_tx(data_root) as conn:
        cursor = conn.execute("DELETE FROM skill_usage WHERE ts < ?", (cutoff,))
        return int(cursor.rowcount or 0)
