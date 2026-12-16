"""空间内容浏览（只读）：真实文件树、虚拟文件树、数据库快照。

- 真实文件：从空间目录出发遍历磁盘文件（包含所有子目录）。
- 虚拟文件：按某个成员的可见库（`access.libraries`）映射成 `user/<uid>/...`、
  `public/...` 逻辑路径；只列出该成员能看到的库。
- 数据库快照：只查询带 `space_id` 的空间作用域表，以及按空间关联的用户/密钥；
  不返回 `password_hash` / `key_hash` / `key_secret`。

所有路径都做跨目录校验（realpath 必须仍在允许根内），不跟随符号链接读文件。
"""

from __future__ import annotations

import datetime
import os
from typing import Any

from server.core.errors import invalid_argument, not_found
from server.repositories import db


DEFAULT_TREE_LIMIT = 5000
MAX_FILE_BYTES = 256 * 1024
DEFAULT_DB_ROWS = 100


def _iso(mtime: float) -> str:
    return datetime.datetime.fromtimestamp(mtime).astimezone().isoformat(timespec="seconds")


def _clean_rel(value: Any, *, allow_empty: bool = True) -> str:
    text = str(value or "").strip().replace("\\", "/")
    if "\x00" in text:
        raise invalid_argument("路径非法")
    if text.startswith("/"):
        raise invalid_argument("路径必须是空间内相对路径")
    parts = [part for part in text.split("/") if part not in ("", ".")]
    if any(part == ".." for part in parts):
        raise invalid_argument("路径不能包含 ..")
    result = "/".join(parts)
    if result == "" and not allow_empty:
        raise invalid_argument("路径不能为空")
    return result


def _within(root: str, path: str) -> bool:
    root_real = os.path.realpath(root)
    path_real = os.path.realpath(path)
    return path_real == root_real or path_real.startswith(root_real + os.sep)


def _ensure_inside(root: str, path: str) -> str:
    real = os.path.realpath(path)
    if not _within(root, real):
        raise invalid_argument("路径越出允许目录")
    return real


def _file_meta(root: str, path: str, rel: str) -> dict[str, Any]:
    info = os.stat(path)
    return {
        "path": rel,
        "size": int(info.st_size),
        "mtime": _iso(info.st_mtime),
        "symlink": os.path.islink(path),
    }


def _read_text(root: str, rel: str, *, max_bytes: int = MAX_FILE_BYTES) -> dict[str, Any]:
    clean = _clean_rel(rel, allow_empty=False)
    full = _ensure_inside(root, os.path.join(os.path.realpath(root), *clean.split("/")))
    if os.path.islink(full) and not _within(root, full):
        raise invalid_argument("路径越出允许目录")
    if not os.path.isfile(full):
        raise not_found("文件不存在")
    try:
        info = os.stat(full)
        size = int(info.st_size)
        mtime = _iso(info.st_mtime)
    except OSError as error:
        raise not_found(f"文件不可访问：{error}") from error
    try:
        with open(full, "rb") as handle:
            raw = handle.read(max_bytes + 1)
    except OSError as error:
        raise not_found(f"文件不可读：{error}") from error
    truncated = len(raw) > max_bytes
    data = raw[:max_bytes]
    binary = b"\x00" in data[:8192]
    content: str | None = None
    if not binary:
        try:
            content = data.decode("utf-8")
        except UnicodeDecodeError:
            if truncated:
                # 截断可能切在 UTF-8 多字节中间；只影响最后几个字符。
                content = data.decode("utf-8", errors="replace")
            else:
                binary = True
    return {
        "path": clean,
        "size": size,
        "mtime": mtime,
        "binary": binary,
        "truncated": truncated,
        "content": content,
    }


def _walk(root: str, start: str, *, limit: int) -> tuple[list[dict[str, Any]], list[dict[str, Any]], bool]:
    """返回 (dirs, files, truncated)，路径相对 root；不跟随符号链接。"""
    real_root = os.path.realpath(root)
    dirs: list[dict[str, Any]] = []
    files: list[dict[str, Any]] = []
    truncated = False
    count = 0
    for dirpath, dirnames, filenames in os.walk(start, followlinks=False):
        dirnames.sort()
        filenames.sort()
        # 移除越出根目录的符号链接目录，避免 os.walk 意外进入。
        kept_dirs = []
        for name in dirnames:
            full = os.path.join(dirpath, name)
            if os.path.islink(full) or not _within(real_root, full):
                continue
            kept_dirs.append(name)
        dirnames[:] = kept_dirs
        for name in dirnames:
            full = os.path.join(dirpath, name)
            rel = os.path.relpath(full, real_root).replace(os.sep, "/")
            if count >= limit:
                truncated = True
                break
            dirs.append({"path": rel})
            count += 1
        if truncated:
            break
        for name in filenames:
            full = os.path.join(dirpath, name)
            rel = os.path.relpath(full, real_root).replace(os.sep, "/")
            if count >= limit:
                truncated = True
                break
            try:
                files.append(_file_meta(real_root, full, rel))
            except OSError:
                continue
            count += 1
        if truncated:
            break
    return dirs, files, truncated


def real_tree(space_dir: str, *, prefix: str = "", limit: int = DEFAULT_TREE_LIMIT) -> dict[str, Any]:
    """空间真实文件树（相对路径）。"""
    root = os.path.realpath(space_dir)
    clean = _clean_rel(prefix)
    start = os.path.realpath(os.path.join(root, *clean.split("/"))) if clean else root
    if not _within(root, start):
        raise invalid_argument("路径越出空间目录")
    if not os.path.isdir(start):
        raise not_found("目录不存在")
    dirs, files, truncated = _walk(root, start, limit=max(1, int(limit or DEFAULT_TREE_LIMIT)))
    return {
        "path": clean,
        "dirs": dirs,
        "files": files,
        "truncated": truncated,
        "count": len(dirs) + len(files),
    }


def read_real_file(space_dir: str, path: str, *, max_bytes: int = MAX_FILE_BYTES) -> dict[str, Any]:
    return _read_text(os.path.realpath(space_dir), path, max_bytes=max_bytes)


def _kind_of(rel: str) -> str:
    name = rel.rsplit("/", 1)[-1]
    if name == "SKILL.md" or "/skills/" in f"/{rel}":
        return "skill"
    if name == "SOUL.md":
        return "soul"
    if name == "MEMORY.md":
        return "overview"
    if "/memories/" in f"/{rel}":
        return "memory"
    if "/resources/" in f"/{rel}":
        return "resource"
    if "/decisions/" in f"/{rel}":
        return "decision"
    if "/captures/" in f"/{rel}":
        return "capture"
    return "file"


def library_tree(space_dir: str, libraries: list[dict[str, Any]], *,
                 limit: int = DEFAULT_TREE_LIMIT) -> dict[str, Any]:
    """按可见 library 生成虚拟文件树（逻辑路径 `user/<uid>/...`、`public/...`）。"""
    root = os.path.realpath(space_dir)
    files: list[dict[str, Any]] = []
    truncated = False
    for library in libraries:
        base = os.path.realpath(str(library.get("base") or ""))
        prefix = str(library.get("prefix") or "")
        if prefix == "" or not _within(root, base) or not os.path.isdir(base):
            continue
        for dirpath, dirnames, filenames in os.walk(base, followlinks=False):
            dirnames.sort()
            filenames.sort()
            dirnames[:] = [name for name in dirnames
                           if not os.path.islink(os.path.join(dirpath, name))]
            for name in filenames:
                full = os.path.join(dirpath, name)
                rel = os.path.relpath(full, base).replace(os.sep, "/")
                virtual = f"{prefix}/{rel}"
                if len(files) >= limit:
                    truncated = True
                    break
                if not _within(base, full):
                    continue
                try:
                    meta = _file_meta(root, full, virtual)
                except OSError:
                    continue
                meta.update({
                    "kind": _kind_of(rel),
                    "layer": library.get("layer"),
                    "author": library.get("author"),
                    "authorName": library.get("authorName"),
                })
                files.append(meta)
            if truncated:
                break
        if truncated:
            break
    files.sort(key=lambda item: str(item.get("path") or ""))
    return {"files": files, "truncated": truncated, "count": len(files)}


def read_library_file(space_dir: str, libraries: list[dict[str, Any]], path: str, *,
                      max_bytes: int = MAX_FILE_BYTES) -> dict[str, Any]:
    """读取个人视角下可见的虚拟文件；不可见或不存在统一 404。"""
    root = os.path.realpath(space_dir)
    clean = _clean_rel(path, allow_empty=False)
    for library in libraries:
        prefix = str(library.get("prefix") or "").rstrip("/")
        if prefix == "" or not clean.startswith(prefix + "/"):
            continue
        base = os.path.realpath(str(library.get("base") or ""))
        if not _within(root, base):
            continue
        rel = clean[len(prefix) + 1:]
        full = _ensure_inside(base, os.path.join(base, *rel.split("/")))
        if not os.path.isfile(full):
            continue
        result = _read_text(base, rel, max_bytes=max_bytes)
        result["path"] = clean
        result["kind"] = _kind_of(rel)
        result["layer"] = library.get("layer")
        result["author"] = library.get("author")
        return result
    raise not_found("虚拟文件不存在或当前视角不可见")


# ---------------------------------------------------------------------------
# 数据库快照（空间作用域，避免泄漏密码/密钥哈希与明文）
# ---------------------------------------------------------------------------

def _rows(conn, sql: str, params: tuple[Any, ...]) -> tuple[list[str], list[dict[str, Any]]]:
    cursor = conn.execute(sql, params)
    columns = [description[0] for description in cursor.description or []]
    rows = [dict(row) for row in cursor.fetchall()]
    return columns, rows


def _table(conn, name: str, sql: str, params: tuple[Any, ...], count_sql: str) -> dict[str, Any]:
    columns, rows = _rows(conn, sql, params)
    total = int(conn.execute(count_sql, params).fetchone()["n"])
    return {
        "name": name,
        "columns": columns,
        "rows": rows,
        "total": total,
        "truncated": total > len(rows),
    }


def space_database(data_root: str, space_id: str, *, limit: int = DEFAULT_DB_ROWS) -> dict[str, Any]:
    """返回空间作用域的数据库快照（只读，排除凭据哈希/明文）。"""
    limit = max(1, min(500, int(limit or DEFAULT_DB_ROWS)))
    tables: list[dict[str, Any]] = []
    with db.connection(data_root) as conn:
        tables.append(_table(
            conn, "spaces",
            "SELECT id, name, owner_user_id, status, storage_mode, storage_path, "
            "settings_json, provider_policy_json, trashed_at, trashed_from, trashed_to, "
            "created_at, updated_at FROM spaces WHERE id = ?",
            (space_id,),
            "SELECT COUNT(*) AS n FROM spaces WHERE id = ?",
        ))
        tables.append(_table(
            conn, "users",
            "SELECT id, name, role, status, created_at, updated_at, last_login_at "
            "FROM users WHERE id IN (SELECT user_id FROM space_members WHERE space_id = ?) "
            "ORDER BY name",
            (space_id,),
            "SELECT COUNT(*) AS n FROM users WHERE id IN "
            "(SELECT user_id FROM space_members WHERE space_id = ?)",
        ))
        tables.append(_table(
            conn, "space_members",
            "SELECT space_id, user_id, role, memory_access, joined_at, invited_by "
            "FROM space_members WHERE space_id = ? ORDER BY joined_at",
            (space_id,),
            "SELECT COUNT(*) AS n FROM space_members WHERE space_id = ?",
        ))
        tables.append(_table(
            conn, "api_keys",
            "SELECT id, name, owner_user_id, key_hint, status, created_at, last_used_at, "
            "expires_at, revoked_at FROM api_keys WHERE id IN "
            "(SELECT key_id FROM api_key_grants WHERE space_id = ?) ORDER BY created_at DESC",
            (space_id,),
            "SELECT COUNT(*) AS n FROM api_keys WHERE id IN "
            "(SELECT key_id FROM api_key_grants WHERE space_id = ?)",
        ))
        tables.append(_table(
            conn, "api_key_grants",
            "SELECT key_id, space_id, permission, created_at FROM api_key_grants "
            "WHERE space_id = ? ORDER BY key_id",
            (space_id,),
            "SELECT COUNT(*) AS n FROM api_key_grants WHERE space_id = ?",
        ))
        for name, order in (
            ("audit_events", "id DESC"),
            ("llm_calls", "id DESC"),
            ("embed_calls", "id DESC"),
            ("skill_usage", "id DESC"),
            ("agent_sessions", "updated_at DESC"),
        ):
            sql = f"SELECT * FROM {name} WHERE space_id = ? ORDER BY {order} LIMIT ?"
            count_sql = f"SELECT COUNT(*) AS n FROM {name} WHERE space_id = ?"
            cursor = conn.execute(sql, (space_id, limit))
            columns = [description[0] for description in cursor.description or []]
            rows = [dict(row) for row in cursor.fetchall()]
            total = int(conn.execute(count_sql, (space_id,)).fetchone()["n"])
            tables.append({
                "name": name,
                "columns": columns,
                "rows": rows,
                "total": total,
                "truncated": total > len(rows),
            })
        # agent_messages 通过 session 归属空间。
        sql = (
            "SELECT m.id, m.session_id, m.role, m.content, m.reasoning, m.steps_json, "
            "m.citations_json, m.evidence_json, m.note, m.interrupted, m.created_at "
            "FROM agent_messages m JOIN agent_sessions s ON s.id = m.session_id "
            "WHERE s.space_id = ? ORDER BY m.id DESC LIMIT ?"
        )
        count_sql = (
            "SELECT COUNT(*) AS n FROM agent_messages m JOIN agent_sessions s "
            "ON s.id = m.session_id WHERE s.space_id = ?"
        )
        cursor = conn.execute(sql, (space_id, limit))
        columns = [description[0] for description in cursor.description or []]
        rows = [dict(row) for row in cursor.fetchall()]
        total = int(conn.execute(count_sql, (space_id,)).fetchone()["n"])
        tables.append({
            "name": "agent_messages",
            "columns": columns,
            "rows": rows,
            "total": total,
            "truncated": total > len(rows),
        })
    return {
        "spaceId": space_id,
        "limit": limit,
        "tables": tables,
    }
