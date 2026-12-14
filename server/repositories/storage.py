"""空间目录与回收站：路径校验、建目录、删除/恢复/清理。

所有空间路径都相对 ``data_root``；拼成绝对路径后 realpath 必须仍在 ``data_root`` 内。
"""

from __future__ import annotations

import datetime
import os
import re
import shutil
from pathlib import Path
from typing import Any

from server.core.errors import ApiError
from server.repositories import memory_store


RESERVED_TOP = {"spaces", "trash", "backups", ".state", "state", "runtime.db"}


def _root(data_root: str) -> str:
    return os.path.realpath(os.path.abspath(os.path.expanduser(data_root)))


def normalize_rel(data_root: str, rel: str, *, error: str = "路径必须是 data_root 内的相对路径") -> str:
    text = str(rel or "").strip().replace("\\", "/")
    if not text:
        raise ApiError("invalid_storage_path", error)
    if os.path.isabs(text) or text.startswith("~"):
        raise ApiError("invalid_storage_path", "不接受绝对路径：" + text)
    parts = Path(text).parts
    if ".." in parts or "." in parts:
        raise ApiError("invalid_storage_path", "路径不能包含 .. 或 .")
    root = _root(data_root)
    full = os.path.realpath(os.path.join(root, *parts))
    if full == root or not full.startswith(root + os.sep):
        raise ApiError("invalid_storage_path", "路径必须位于 data_root 内")
    return "/".join(parts)


def validate_storage_path(data_root: str, rel: str, *, space_id: str | None = None,
                          others: list[dict[str, Any]] | None = None,
                          mode: str = "custom") -> str:
    """校验自定义空间路径；返回规范化相对路径。"""
    clean = normalize_rel(data_root, rel)
    first = Path(clean).parts[0]
    if mode == "managed":
        if space_id and clean != f"spaces/{space_id}":
            raise ApiError("invalid_storage_path", "托管空间路径必须由服务端生成")
    elif first in RESERVED_TOP:
        raise ApiError("invalid_storage_path", f"自定义路径不能使用保留目录：{first}")
    if mode != "managed" and (clean == "spaces" or clean.startswith("spaces/")):
        raise ApiError("invalid_storage_path", "spaces/ 是托管空间保留区")
    full = os.path.realpath(os.path.join(_root(data_root), clean))
    for other in others or []:
        if space_id and other.get("id") == space_id:
            continue
        other_rel = str(other.get("storagePath") or "")
        if not other_rel:
            continue
        other_full = os.path.realpath(os.path.join(_root(data_root), other_rel))
        if full == other_full or full.startswith(other_full + os.sep) or other_full.startswith(full + os.sep):
            raise ApiError("invalid_storage_path", f"路径与空间 {other.get('name') or other.get('id')} 重叠")
    return clean


def resolve_space_dir(space: dict[str, Any], data_root: str,
                      others: list[dict[str, Any]] | None = None) -> str:
    """由登记值解析绝对路径；不信任前端传入的任何路径。"""
    rel = str(space.get("storagePath") or "")
    mode = str(space.get("storageMode") or "managed")
    clean = validate_storage_path(data_root, rel, space_id=str(space.get("id") or "") or None,
                                  others=others, mode=mode)
    return os.path.join(_root(data_root), *clean.split("/"))


def ensure_space_dir(space: dict[str, Any], data_root: str,
                     others: list[dict[str, Any]] | None = None) -> str:
    path = resolve_space_dir(space, data_root, others)
    os.makedirs(path, exist_ok=True)
    memory_store.ensure_space_layout(path)
    return path


def ensure_member_dir(space_dir: str, user_id: str) -> str:
    memory_store.ensure_member_layout(space_dir, user_id)
    return memory_store.member_dir(space_dir, user_id)


def trash_config(config: dict[str, Any]) -> dict[str, Any]:
    trash = config.get("trash") if isinstance(config.get("trash"), dict) else {}
    return {
        "enabled": bool(trash.get("enabled", True)),
        "path": str(trash.get("path") or "trash"),
        "retentionDays": int(trash.get("retentionDays", 30) or 0),
        "autoPurge": bool(trash.get("autoPurge", True)),
    }


def trash_root(config: dict[str, Any], data_root: str, *, create: bool = True) -> str:
    """回收站根目录；启用时路径必须合法（相对 data_root）。"""
    section = trash_config(config)
    if not section["enabled"]:
        raise ApiError("trash_disabled", "回收站未启用")
    rel = section["path"]
    clean = validate_trash_path(data_root, rel)
    root = os.path.join(_root(data_root), *clean.split("/"))
    if create:
        os.makedirs(root, exist_ok=True)
    return root


def validate_trash_path(data_root: str, rel: str) -> str:
    clean = normalize_rel(data_root, rel, error="回收站路径必须是 data_root 内的相对路径")
    first = Path(clean).parts[0]
    if first in {"spaces", "backups", ".state", "state"}:
        raise ApiError("invalid_storage_path", f"回收站不能放在保留目录：{first}")
    if clean == "runtime.db":
        raise ApiError("invalid_storage_path", "回收站路径非法")
    return clean


def move_to_trash(space: dict[str, Any], data_root: str, config: dict[str, Any]) -> dict[str, Any]:
    """把空间目录移到回收站，返回相对路径信息。"""
    root = trash_root(config, data_root)
    source = resolve_space_dir(space, data_root)
    if not os.path.isdir(source):
        raise ApiError("internal", f"空间目录不存在：{source}")
    stamp = datetime.datetime.now().astimezone().strftime("%Y%m%d%H%M%S")
    target = os.path.join(root, "spaces", f"{space['id']}-{stamp}")
    os.makedirs(os.path.dirname(target), exist_ok=True)
    shutil.move(source, target)
    return {
        "from": os.path.relpath(source, _root(data_root)).replace(os.sep, "/"),
        "to": os.path.relpath(target, _root(data_root)).replace(os.sep, "/"),
        "path": target,
    }


def restore_from_trash(space: dict[str, Any], data_root: str, config: dict[str, Any]) -> dict[str, Any]:
    """把回收站目录移回原路径；目标已存在则拒绝。"""
    root = trash_root(config, data_root)
    trashed_rel = str(space.get("trashedTo") or "")
    if trashed_rel:
        source = os.path.join(_root(data_root), *trashed_rel.split("/"))
    else:
        candidates = []
        directory = os.path.join(root, "spaces")
        try:
            for name in os.listdir(directory):
                if name.startswith(f"{space['id']}-"):
                    candidates.append(os.path.join(directory, name))
        except FileNotFoundError:
            candidates = []
        if not candidates:
            raise ApiError("not_found", "回收站里找不到该空间的目录；请手动检查")
        source = sorted(candidates)[-1]
    if not os.path.isdir(source):
        raise ApiError("not_found", "回收站目录不存在；请手动检查")
    target_rel = str(space.get("trashedFrom") or space.get("storagePath") or "")
    target = os.path.join(_root(data_root), *target_rel.split("/"))
    if os.path.exists(target):
        raise ApiError("conflict", f"原路径已被占用：{target_rel}；请先清理后重试")
    os.makedirs(os.path.dirname(target), exist_ok=True)
    shutil.move(source, target)
    return {"to": target_rel, "path": target}


def remove_space_dir(space: dict[str, Any], data_root: str) -> None:
    path = resolve_space_dir(space, data_root)
    if os.path.isdir(path):
        shutil.rmtree(path)


def remove_trash_dir(space: dict[str, Any], data_root: str, config: dict[str, Any]) -> None:
    trashed_rel = str(space.get("trashedTo") or "")
    if not trashed_rel:
        return
    path = os.path.join(_root(data_root), *trashed_rel.split("/"))
    root = os.path.realpath(os.path.join(trash_root(config, data_root)))
    full = os.path.realpath(path)
    if not full.startswith(root + os.sep):
        raise ApiError("invalid_storage_path", "拒绝删除回收站之外的目录")
    if os.path.isdir(full):
        shutil.rmtree(full)


def purge_expired(data_root: str, config: dict[str, Any], spaces: list[dict[str, Any]]) -> list[str]:
    """按 retentionDays 清理到期空间；返回被清理的 space id。"""
    section = trash_config(config)
    days = section["retentionDays"]
    if days <= 0 or not section["enabled"]:
        return []
    cutoff = datetime.datetime.now().astimezone() - datetime.timedelta(days=days)
    removed: list[str] = []
    for space in spaces:
        if str(space.get("status")) != "trashed":
            continue
        trashed_at = space.get("trashedAt")
        if not trashed_at:
            continue
        try:
            moment = datetime.datetime.fromisoformat(str(trashed_at))
        except ValueError:
            continue
        if moment > cutoff:
            continue
        try:
            remove_trash_dir(space, data_root, config)
        except OSError:
            continue
        removed.append(space["id"])
    return removed


def directory_stats(path: str) -> dict[str, Any]:
    files = 0
    total = 0
    for dirpath, _dirnames, names in os.walk(path):
        for name in names:
            full = os.path.join(dirpath, name)
            try:
                total += os.path.getsize(full)
                files += 1
            except OSError:
                continue
    return {"files": files, "bytes": total}


# ---------------------------------------------------------------------------
# 空间备份：<data_root>/backups/<space_id>/<YYYYmmdd-HHMMSS>/
# ---------------------------------------------------------------------------

_BACKUP_NAME = re.compile(r"^\d{8}-\d{6}(?:-\d{1,3})?$")


def _tree_stats(path: str) -> tuple[int, int]:
    files = 0
    total = 0
    for directory, _dirs, names in os.walk(path):
        for name in names:
            full = os.path.join(directory, name)
            files += 1
            try:
                total += os.path.getsize(full)
            except OSError:
                pass
    return files, total


def _backup_root(data_root: str, space_id: str) -> str:
    return os.path.join(_root(data_root), "backups", str(space_id))


def create_space_backup(space_dir: str, data_root: str, space_id: str, *,
                        keep: int = 7) -> dict[str, Any]:
    """复制整个空间目录到 backups/<space_id>/<时间>，并按 keep 清理旧备份。"""
    source = os.path.realpath(os.path.abspath(space_dir))
    if not os.path.isdir(source):
        raise ApiError("not_found", "空间目录不存在，无法备份")
    root = _backup_root(data_root, space_id)
    os.makedirs(root, exist_ok=True)
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    name = stamp
    suffix = 1
    while os.path.exists(os.path.join(root, name)):
        name = f"{stamp}-{suffix}"
        suffix += 1
    target = os.path.join(root, name)
    shutil.copytree(source, target)
    files, size = _tree_stats(target)
    if keep > 0:
        for old in sorted(os.listdir(root), reverse=True)[keep:]:
            full = os.path.join(root, old)
            if _BACKUP_NAME.match(old) and os.path.isdir(full):
                shutil.rmtree(full, ignore_errors=True)
    return {"name": name, "createdAt": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
            "files": files, "bytes": size}


def list_space_backups(data_root: str, space_id: str) -> list[dict[str, Any]]:
    root = _backup_root(data_root, space_id)
    if not os.path.isdir(root):
        return []
    rows = []
    for name in sorted(os.listdir(root), reverse=True):
        full = os.path.join(root, name)
        if not (_BACKUP_NAME.match(name) and os.path.isdir(full)):
            continue
        files, size = _tree_stats(full)
        created_at = datetime.datetime.fromtimestamp(
            os.path.getmtime(full)).astimezone().isoformat(timespec="seconds")
        rows.append({"name": name, "createdAt": created_at, "files": files, "bytes": size})
    return rows


def remove_space_backups(data_root: str, space_id: str) -> None:
    """空间彻底删除时清掉它的备份目录，避免孤儿占用。"""
    root = os.path.realpath(_backup_root(data_root, space_id))
    backups_root = os.path.realpath(os.path.join(_root(data_root), "backups"))
    if not root.startswith(backups_root + os.sep):
        raise ApiError("invalid_storage_path", "拒绝删除备份目录之外的路径")
    if os.path.isdir(root):
        shutil.rmtree(root, ignore_errors=True)


def restore_space_backup(space_dir: str, data_root: str, space_id: str,
                         name: str) -> dict[str, Any]:
    """先给当前状态做安全备份，再用指定备份覆盖空间目录。"""
    if not _BACKUP_NAME.match(str(name or "")):
        raise ApiError("invalid_argument", "备份名不合法")
    root = _backup_root(data_root, space_id)
    source = os.path.join(root, name)
    if not os.path.isdir(source):
        raise ApiError("not_found", "备份不存在")
    space_dir = os.path.realpath(os.path.abspath(space_dir))
    os.makedirs(space_dir, exist_ok=True)
    safety = create_space_backup(space_dir, data_root, space_id, keep=0)
    for child in os.listdir(space_dir):
        full = os.path.join(space_dir, child)
        if os.path.isdir(full) and not os.path.islink(full):
            shutil.rmtree(full)
        else:
            os.unlink(full)
    shutil.copytree(source, space_dir, dirs_exist_ok=True)
    return {"ok": True, "restoredFrom": name, "safetyBackup": safety["name"]}
