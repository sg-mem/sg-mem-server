"""后台调度：空间蒸馏定时任务 + 蒸馏产物自动发布。

单进程线程，每 60 秒扫一次：

- `distill.schedule`（5 段 cron：分 时 日 月 周；空=关闭）到点触发一次蒸馏；
- `distill.autoPublishHours > 0` 时，把超时的 pending 草稿自动发布。

任务只做「到点触发」，失败只写日志，不影响服务；同一空间同一分钟只跑一次
（`meta.distill_last:<space_id>`）。LLM 未启用时蒸馏返回 note，不产生产物。
"""

from __future__ import annotations

import datetime
import logging
import threading

import db
import distill
import memory_store
import providers
import registry
import settings as space_settings
import storage

log = logging.getLogger("sg-mem.scheduler")

TICK_SECONDS = 60


def _match_field(value: int, field: str, *, low: int, high: int) -> bool:
    field = str(field or "*").strip()
    if field in ("*", "?"):
        return True
    for part in field.split(","):
        part = part.strip()
        if not part:
            continue
        if "/" in part:
            base, step_text = part.split("/", 1)
            try:
                step = int(step_text)
            except ValueError:
                continue
            if step <= 0:
                continue
            if base in ("*", ""):
                start, end = low, high
            elif "-" in base:
                left, right = base.split("-", 1)
                start, end = int(left), int(right)
            else:
                start = end = int(base)
            if start <= value <= end and (value - start) % step == 0:
                return True
            continue
        if "-" in part:
            left, right = part.split("-", 1)
            if int(left) <= value <= int(right):
                return True
            continue
        if value == int(part):
            return True
    return False


def cron_matches(expr: str, moment: datetime.datetime) -> bool:
    fields = str(expr or "").split()
    if len(fields) != 5:
        return False
    minute, hour, day, month, weekday = fields
    # cron 周：0/7=周日；Python weekday(): 周一=0，这里转换。
    cron_weekday = (moment.weekday() + 1) % 7
    return (_match_field(moment.minute, minute, low=0, high=59)
            and _match_field(moment.hour, hour, low=0, high=23)
            and _match_field(moment.day, day, low=1, high=31)
            and _match_field(moment.month, month, low=1, high=12)
            and _match_field(cron_weekday, weekday, low=0, high=7))


def _last_run(data_root: str, space_id: str) -> str | None:
    with db.connection(data_root) as conn:
        return db.get_meta(conn, f"distill_last:{space_id}")


def _set_last_run(data_root: str, space_id: str, stamp: str) -> None:
    with db.write_tx(data_root) as conn:
        db.set_meta(conn, f"distill_last:{space_id}", stamp)


def _run_space(config: dict, space: dict, resolved: dict) -> dict:
    data_root = config["data_dir"]
    space_dir = storage.ensure_space_dir(space, data_root, registry.all_spaces(data_root))
    llm_config = dict((providers.config_for_space(space, config).get("llm") or {}))
    result = distill.distill_space(space_dir, llm_config, actor="system:scheduler",
                                   actor_name="定时蒸馏", max_entries=6)
    registry.audit(data_root, actor_kind="system", action="space.distill.schedule",
                   space_id=space["id"], target=None,
                   detail={"drafts": len(result.get("drafts") or []),
                           "note": result.get("note")})
    return result


def run_once(config: dict, now: datetime.datetime | None = None) -> dict:
    """执行一轮检查（供线程与测试调用）。"""
    now = now or datetime.datetime.now().astimezone()
    data_root = config["data_dir"]
    spaces = registry.list_spaces(data_root, user_id=None, view="all")
    triggered: list[str] = []
    auto_published: list[str] = []
    purged: list[str] = []
    trashed = [space for space in spaces if space.get("status") == "trashed"]
    if trashed:
        try:
            purged = storage.purge_expired(data_root, config, trashed)
            for space_id in purged:
                registry.purge_space(data_root, space_id, actor_user_id="system:scheduler")
        except Exception as error:  # noqa: BLE001
            log.warning("回收站清理失败：%s", error)
    for space in spaces:
        if space.get("status") != "active":
            continue
        try:
            resolved = space_settings.resolve_space_settings(space, config)
        except Exception:
            continue
        distill_cfg = resolved.get("distill") or {}
        try:
            space_dir = storage.resolve_space_dir(space, data_root)
        except Exception:
            continue
        # 自动发布
        hours = int(distill_cfg.get("autoPublishHours") or 0)
        if hours > 0:
            try:
                auto_published.extend(memory_store.auto_publish_due(space_dir, hours))
            except Exception as error:  # noqa: BLE001
                log.warning("自动发布失败 %s：%s", space["id"], error)
        # 定时蒸馏
        schedule = str(distill_cfg.get("schedule") or "").strip()
        if not schedule or distill_cfg.get("enabled") is False:
            continue
        if not cron_matches(schedule, now):
            continue
        stamp = now.strftime("%Y-%m-%dT%H:%M")
        if _last_run(data_root, space["id"]) == stamp:
            continue
        _set_last_run(data_root, space["id"], stamp)
        try:
            _run_space(config, space, resolved)
            triggered.append(space["id"])
        except Exception as error:  # noqa: BLE001
            log.warning("定时蒸馏失败 %s：%s", space["id"], error)
    return {"triggered": triggered, "autoPublished": auto_published, "purged": purged}


def start(app_state, interval: int = TICK_SECONDS) -> threading.Event:
    """启动后台线程；返回 stop event。"""
    stop = threading.Event()

    def _loop() -> None:
        while not stop.wait(interval):
            try:
                run_once(app_state.config)
            except Exception as error:  # noqa: BLE001 - 调度线程不能死
                log.warning("调度轮询失败：%s", error)

    threading.Thread(target=_loop, daemon=True, name="sg-mem-scheduler").start()
    return stop
