"""记忆查询命令：memory search / list / read / tree / overview。"""

from __future__ import annotations

import os
from typing import Any, Optional

import typer

from server.core import providers
from server.domain import access
from server.repositories import memory_store
from server.repositories import search_store

from .app import app
from .common import data_dir, emit, fail, load_config, options, space_context, table


memory_app = typer.Typer(help="记忆数据查询", no_args_is_help=True)
app.add_typer(memory_app, name="memory")


@memory_app.command("search")
def memory_search(
    ctx: typer.Context,
    query: str = typer.Argument(..., help="检索词"),
    type_: Optional[str] = typer.Option(None, "--type", help="按类型过滤"),
    tag: list[str] = typer.Option([], "--tag", help="按标签过滤（可重复）"),
    limit: int = typer.Option(8, "--limit", help="返回条数上限（最大 50）"),
) -> None:
    """关键词 + 可选向量融合检索。"""
    state = options(ctx)
    data_root = data_dir(state)
    context = space_context(state, data_root)
    config = load_config(state)
    embedding = providers.config_for_space(context["space"], config).get("embedding") or {}
    libraries = access.libraries(context["space_dir"], context["identity"])
    vectors = os.path.join(data_root, "state", "vectors", f"{context['space']['id']}.json")
    payload = {"query": query}
    if type_:
        payload["type"] = type_
    if tag:
        payload["tags"] = list(tag)
    payload["limit"] = max(1, min(50, int(limit)))
    result = search_store.search(context["space_dir"], payload, embedding,
                                 libraries=libraries, vectors_path=vectors)
    if not result.get("ok"):
        fail(state, str(result.get("message") or "检索失败"))
    rows = [[item["score"], item["type"], item["title"], item["uri"], item.get("snippet", "")[:60]]
            for item in result.get("results", [])]
    header = f"检索 \"{query}\"（mode={result.get('mode')}，命中 {len(rows)} 条）"
    emit(state, result, text=header + "\n" + table(
        ["score", "类型", "标题", "uri", "摘要"], rows))


@memory_app.command("list")
def memory_list(
    ctx: typer.Context,
    type_: Optional[str] = typer.Option(None, "--type", help="按类型过滤"),
    layer: Optional[str] = typer.Option(None, "--layer", help="self / space"),
    limit: int = typer.Option(20, "--limit", help="返回条数上限（最大 100）"),
    offset: int = typer.Option(0, "--offset", help="偏移"),
) -> None:
    """列出条目（不含正文）。"""
    state = options(ctx)
    data_root = data_dir(state)
    context = space_context(state, data_root)
    libraries = access.libraries(context["space_dir"], context["identity"])
    body: dict[str, Any] = {"limit": limit, "offset": offset}
    if type_:
        body["type"] = type_
    if layer:
        body["layer"] = layer
    result = memory_store.list_entries(context["space_dir"], body, libraries)
    rows = [[entry["uri"], entry["type"], entry["title"], entry["layer"],
             entry["author"], entry["updated"]] for entry in result["entries"]]
    text = (f"共 {result['total']} 条，显示 {result['offset']}~"
            f"{result['offset'] + len(rows) - 1 if rows else 0}\n"
            + table(["uri", "类型", "标题", "层", "作者", "更新时间"], rows))
    emit(state, result, text=text)


@memory_app.command("read")
def memory_read(ctx: typer.Context, uri: str = typer.Argument(..., help="记忆 uri")) -> None:
    """读取单条记忆正文。"""
    state = options(ctx)
    data_root = data_dir(state)
    context = space_context(state, data_root)
    entry = memory_store.read_entry(context["space_dir"], uri)
    if entry is None:
        fail(state, f"条目不存在：{uri}")
    meta = [["uri", entry["uri"]], ["type", entry["type"]], ["title", entry["title"]],
            ["tags", ", ".join(entry["tags"])], ["layer", entry["layer"]],
            ["author", entry["author"]], ["created", entry["created"]],
            ["updated", entry["updated"]]]
    text = table(["项目", "值"], meta) + "\n\n" + str(entry.get("body") or "")
    emit(state, entry, text=text)


@memory_app.command("tree")
def memory_tree(ctx: typer.Context) -> None:
    """空间目录树（可见 Markdown 文件）。"""
    state = options(ctx)
    data_root = data_dir(state)
    context = space_context(state, data_root)
    libraries = access.libraries(context["space_dir"], context["identity"])
    nodes = memory_store.walk_tree(context["space_dir"], libraries)
    rows = [[node.get("uri"), node.get("layer"), node.get("size"), node.get("updatedAt")]
            for node in nodes]
    emit(state, nodes, headers=["uri", "层", "字节", "更新时间"], rows=rows)


@memory_app.command("overview")
def memory_overview(ctx: typer.Context,
                    layer: str = typer.Option("self", "--layer", help="self / space")) -> None:
    """MEMORY.md 风格的文本总览。"""
    state = options(ctx)
    data_root = data_dir(state)
    context = space_context(state, data_root)
    libraries = access.libraries(context["space_dir"], context["identity"])
    entries = memory_store.scan_entries(context["space_dir"], libraries)
    if layer == "space":
        entries = [entry for entry in entries if entry["layer"] == memory_store.LAYER_SPACE]
    text = memory_store.overview_text(entries)
    emit(state, {"content": text, "count": len(entries)}, text=text)
