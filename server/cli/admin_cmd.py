"""运维命令：stats、observability、capture、audit。"""

from __future__ import annotations

import os
from typing import Optional

import typer

from server.domain import capture
from server.repositories import db
from server.repositories import observability
from server.repositories import registry
from server.repositories import storage

from .app import app
from .common import data_dir, emit, fail, options, space_context


@app.command()
def stats(ctx: typer.Context) -> None:
    """服务整体计数与数据目录占用。"""
    state = options(ctx)
    data_root = data_dir(state)
    if not os.path.isdir(data_root):
        fail(state, f"数据目录不存在：{data_root}")
    db.init_db(data_root)
    counts = registry.stats(data_root)
    disk = storage.directory_stats(data_root)
    payload = {"dataDir": data_root, "counts": counts, "disk": disk}
    rows = [["用户", counts["users"]], ["空间", counts["spaces"]],
            ["回收站空间", counts["trashedSpaces"]], ["有效 key", counts["keys"]],
            ["成员关系", counts["members"]], ["文件数", disk["files"]],
            ["占用", f"{disk['bytes'] / 1024 / 1024:.2f} MB"]]
    emit(state, payload, headers=["项目", "值"], rows=rows)


observability_app = typer.Typer(help="LLM/嵌入调用观测（离线读库）", no_args_is_help=True)
app.add_typer(observability_app, name="observability")


@observability_app.command("summary")
def observability_summary(
    ctx: typer.Context,
    hours: int = typer.Option(24, "--hours", help="统计窗口（小时）"),
) -> None:
    """最近 N 小时的 LLM / 嵌入调用汇总。"""
    state = options(ctx)
    data_root = data_dir(state)
    db.init_db(data_root)
    payload = observability.summary(data_root, hours=hours)
    rows = [["窗口", f"{payload['windowHours']} 小时"],
            ["LLM 调用", payload["llm"].get("total")],
            ["LLM 失败", payload["llm"].get("errors")],
            ["嵌入调用", payload["embed"].get("total")],
            ["嵌入失败", payload["embed"].get("errors")],
            ["在途", payload.get("inflight")]]
    emit(state, payload, headers=["项目", "值"], rows=rows)


@observability_app.command("llm")
def observability_llm(
    ctx: typer.Context,
    limit: int = typer.Option(20, "--limit", help="条数上限"),
) -> None:
    """最近的 LLM 调用记录。"""
    state = options(ctx)
    data_root = data_dir(state)
    db.init_db(data_root)
    rows = observability.list_llm_calls(data_root, limit=limit)
    table_rows = [[row.get("ts"), row.get("model"), row.get("status"),
                   row.get("durationMs"), row.get("httpStatus"), row.get("error")] for row in rows]
    emit(state, rows, headers=["时间", "模型", "状态", "耗时ms", "HTTP", "错误"], rows=table_rows)


@observability_app.command("embed")
def observability_embed(
    ctx: typer.Context,
    limit: int = typer.Option(20, "--limit", help="条数上限"),
) -> None:
    """最近的嵌入调用记录。"""
    state = options(ctx)
    data_root = data_dir(state)
    db.init_db(data_root)
    rows = observability.list_embed_calls(data_root, limit=limit)
    table_rows = [[row.get("ts"), row.get("kind"), row.get("model"), row.get("status"),
                   row.get("durationMs"), row.get("inputs"), row.get("error")] for row in rows]
    emit(state, rows, headers=["时间", "类型", "模型", "状态", "耗时ms", "输入数", "错误"],
          rows=table_rows)


capture_app = typer.Typer(help="会话捕获统计", no_args_is_help=True)
app.add_typer(capture_app, name="capture")


@capture_app.command("stats")
def capture_stats(ctx: typer.Context) -> None:
    """当前空间捕获行数与文件数。"""
    state = options(ctx)
    data_root = data_dir(state)
    context = space_context(state, data_root)
    counts = capture.count_captures(context["space_dir"])
    emit(state, {"spaceId": context["space"]["id"], **counts},
          text=f"捕获行数：{counts.get('lines', 0)}\n文件数：{counts.get('files', 0)}")


audit_app = typer.Typer(help="审计事件", no_args_is_help=True)
app.add_typer(audit_app, name="audit")


@audit_app.command("list")
def audit_list(
    ctx: typer.Context,
    limit: int = typer.Option(50, "--limit", help="条数上限"),
    space: Optional[str] = typer.Option(None, "--space-id", help="只看某个空间"),
) -> None:
    """最近的审计事件。"""
    state = options(ctx)
    data_root = data_dir(state)
    db.init_db(data_root)
    events = registry.list_audit(data_root, limit=limit, space_id=space)
    rows = [[event.get("ts"), event.get("actorKind") or event.get("actor_kind"),
             event.get("action"), event.get("target"), event.get("spaceId")] for event in events]
    emit(state, events, headers=["时间", "主体", "动作", "对象", "空间"], rows=rows)
