"""技能命令：list / read / crystallize / verify / export。"""

from __future__ import annotations

import os
from typing import Optional

import typer

from server.core import providers
from server.core import settings as space_settings
from server.domain import skill_agent
from server.repositories import skill_store

from .app import app
from .common import data_dir, emit, fail, load_config, options, space_context, table


skills_app = typer.Typer(help="技能查询与运维", no_args_is_help=True)
app.add_typer(skills_app, name="skills")


def _layer(value: Optional[str]) -> str:
    layer = str(value or "space").strip()
    if layer not in (skill_store.LAYER_SELF, skill_store.LAYER_SPACE):
        raise typer.BadParameter("--layer 只能是 self / space")
    return layer


def _owner(context: dict, layer: str, user: Optional[str]) -> Optional[str]:
    if layer == skill_store.LAYER_SPACE:
        return None
    return str(user or context["identity"].user_id)


@skills_app.command("list")
def skills_list(
    ctx: typer.Context,
    layer: Optional[str] = typer.Option(None, "--layer", help="self / space（默认 space）"),
    user: Optional[str] = typer.Option(None, "--user", help="个人技能 owner（默认空间 owner）"),
    status: Optional[str] = typer.Option(None, "--status", help="按状态过滤"),
) -> None:
    """列出技能（含未发布）。"""
    state = options(ctx)
    context = space_context(state, data_dir(state))
    target_layer = _layer(layer)
    rows = skill_store.list_skills(context["space_dir"], target_layer,
                                   _owner(context, target_layer, user),
                                   include_unpublished=True)
    if status:
        rows = [row for row in rows if row.get("status") == status]
    emit(state, {"skills": rows, "layer": target_layer},
         headers=["name", "layer", "status", "v", "title", "证据", "置信度", "更新"],
         rows=[[row["name"], row["layer"], row["status"], row["currentVersion"] or row["latestVersion"],
                row["title"], row["evidenceCount"], row["confidence"],
                str(row.get("updatedAt") or "")[:19]] for row in rows])


@skills_app.command("read")
def skills_read(
    ctx: typer.Context,
    name: str = typer.Argument(..., help="技能名"),
    layer: Optional[str] = typer.Option(None, "--layer", help="self / space（默认 space）"),
    user: Optional[str] = typer.Option(None, "--user", help="个人技能 owner"),
    version: Optional[int] = typer.Option(None, "--version", help="版本号；默认当前发布/最新"),
) -> None:
    """读取技能正文。"""
    state = options(ctx)
    context = space_context(state, data_dir(state))
    target_layer = _layer(layer)
    owner = _owner(context, target_layer, user)
    if version is not None:
        loaded = skill_store.read_version(context["space_dir"], target_layer, owner, name, version)
    else:
        loaded = skill_store.published_skill(context["space_dir"], target_layer, owner, name)
        if loaded is None:
            meta = skill_store.read_skill(context["space_dir"], target_layer, owner, name)
            if meta and meta["meta"].get("versions"):
                latest = max(meta["meta"]["versions"],
                             key=lambda row: int(row.get("version") or 0))
                loaded = skill_store.read_version(context["space_dir"], target_layer, owner,
                                                  name, int(latest["version"]))
    if loaded is None:
        fail(state, f"技能不存在：{name}")
    emit(state, loaded, text=f"# {loaded['title']}（{loaded['layer']}/{loaded['name']} v{loaded['version']}）\n\n"
                             f"{loaded['content']}")


@skills_app.command("crystallize")
def skills_crystallize(
    ctx: typer.Context,
    layer: Optional[str] = typer.Option(None, "--layer", help="self / space（默认 space）"),
    user: Optional[str] = typer.Option(None, "--user", help="个人技能 owner"),
    dry_run: bool = typer.Option(False, "--dry-run", help="只预览，不落盘"),
) -> None:
    """手动跑一轮技能结晶。"""
    state = options(ctx)
    data_root = data_dir(state)
    context = space_context(state, data_root)
    target_layer = _layer(layer)
    owner = _owner(context, target_layer, user)
    config = load_config(state)
    resolved = space_settings.resolve_space_settings(context["space"], config)
    cfg = resolved.get("skills") or {}
    result = skill_agent.crystallize(
        space_dir=context["space_dir"], layer=target_layer, owner_user_id=owner,
        app_config=providers.config_for_space(context["space"], config), skills_cfg=cfg,
        dry_run=dry_run)
    emit(state, result, text=f"结晶完成：created={len(result.get('created') or [])} "
                             f"updated={len(result.get('updated') or [])} "
                             f"submitted={len(result.get('submitted') or [])}"
                             + (f"\n{result.get('note')}" if result.get("note") else ""))


@skills_app.command("verify")
def skills_verify(ctx: typer.Context) -> None:
    """校验两层全部版本文件的 hash。"""
    state = options(ctx)
    context = space_context(state, data_dir(state))
    checked = 0
    broken: list[dict] = []
    for layer in (skill_store.LAYER_SPACE, skill_store.LAYER_SELF):
        if layer == skill_store.LAYER_SPACE:
            owners: list[Optional[str]] = [None]
        else:
            from server.repositories import registry
            owners = [row["userId"] for row in registry.list_members(
                data_dir(state), context["space"]["id"])]
        for owner in owners:
            for row in skill_store.list_skills(context["space_dir"], layer, owner,
                                               include_unpublished=True):
                loaded = skill_store.read_skill(context["space_dir"], layer, owner, row["name"])
                if loaded is None:
                    continue
                for item in loaded["meta"].get("versions") or []:
                    checked += 1
                    try:
                        skill_store.read_version(context["space_dir"], layer, owner,
                                                 row["name"], int(item["version"]))
                    except Exception as error:  # noqa: BLE001
                        broken.append({"layer": layer, "name": row["name"],
                                       "version": item["version"], "error": str(error)})
    emit(state, {"checked": checked, "broken": broken},
         text=f"校验 {checked} 个版本，损坏 {len(broken)} 个"
              + ("\n" + "\n".join(f"- {row['layer']}/{row['name']} v{row['version']}: {row['error']}"
                                   for row in broken) if broken else ""))


@skills_app.command("export")
def skills_export(
    ctx: typer.Context,
    name: str = typer.Argument(..., help="技能名"),
    layer: Optional[str] = typer.Option(None, "--layer", help="self / space（默认 space）"),
    user: Optional[str] = typer.Option(None, "--user", help="个人技能 owner"),
    version: Optional[int] = typer.Option(None, "--version", help="版本号"),
    out: Optional[str] = typer.Option(None, "--out", help="输出文件路径；缺省打印到 stdout"),
) -> None:
    """导出为 SKILL.md。"""
    state = options(ctx)
    context = space_context(state, data_dir(state))
    target_layer = _layer(layer)
    owner = _owner(context, target_layer, user)
    if version is not None:
        loaded = skill_store.read_version(context["space_dir"], target_layer, owner, name, version)
    else:
        loaded = skill_store.published_skill(context["space_dir"], target_layer, owner, name)
    if loaded is None:
        fail(state, f"技能不存在：{name}")
    tags = ", ".join(str(tag) for tag in loaded.get("tags") or [])
    head = ["---", f"name: {loaded['name']}", f"layer: {loaded['layer']}",
            f"version: {loaded['version']}", f"title: {loaded['title']}",
            f"description: {loaded['description']}", f"tags: [{tags}]", "---", ""]
    content = "\n".join(head) + str(loaded.get("content") or "").lstrip()
    if out:
        path = os.path.abspath(out)
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(content)
        emit(state, {"path": path}, text=f"已写入 {path}")
    else:
        emit(state, {"content": content}, text=content)
