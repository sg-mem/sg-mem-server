#!/usr/bin/env python3
"""一次性迁移：旧 ``users.json`` + ``users/<id>/`` → ``runtime.db`` + ``spaces/<id>/``。

用法（必须先停服务）::

    python3 server/tools/migrate_legacy.py --data-dir ~/sg-mem --dry-run
    python3 server/tools/migrate_legacy.py --data-dir ~/sg-mem --apply

- dry-run 只读：报告将建多少用户/空间/key、搬哪些目录。
- apply：建库 → 搬目录 → 单事务写入注册表 → 旧注册表改名 ``users.json.migrated``。
- 旧 tokenHash 原样迁入 ``api_keys.key_hash``，并给每个用户一条其初始空间的 write grant。
- 旧目录里的条目补 ``layer/author/authorName``；``resources/*.md`` 归到 ``resources/notes/``。
"""

from __future__ import annotations

import argparse
import datetime
import json
import os
import shutil
import sys
from typing import Any

from server.repositories import db
from server.repositories import memory_store
from server.repositories import storage
from server.repositories.registry.common import clean_username


ROOT_MEMORY_ITEMS = ("MEMORY.md", "AGENTS.md", "memories", "resources", "decisions", "captures")


def iso_now() -> str:
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def _read_registry(path: str) -> dict[str, Any]:
    with open(path, "r", encoding="utf-8") as handle:
        parsed = json.load(handle)
    if not isinstance(parsed, dict) or not isinstance(parsed.get("users"), list):
        raise SystemExit("users.json 结构不合法")
    return parsed


def _renumber(path: str, suffix: str) -> str:
    candidate = path
    index = 1
    while os.path.exists(candidate):
        index += 1
        candidate = f"{path}-{index}{suffix}" if suffix else f"{path}-{index}"
    return candidate


def _move_merge(source: str, target: str) -> None:
    """目录已存在时逐项合并，避免把旧 memories/ 改成 memories-1/。"""
    if os.path.isdir(source) and os.path.isdir(target):
        for name in sorted(os.listdir(source)):
            _move_merge(os.path.join(source, name), os.path.join(target, name))
        os.rmdir(source)
        return
    _move(source, target)


def _move(source: str, target: str) -> None:
    if not os.path.exists(source):
        return
    os.makedirs(os.path.dirname(target), exist_ok=True)
    if os.path.exists(target):
        target = _renumber(target, "")
    try:
        os.rename(source, target)
    except OSError:
        shutil.copytree(source, target, symlinks=False)
        shutil.rmtree(source)


def _annotate(space_dir: str, user_id: str, user_name: str) -> int:
    """补 frontmatter，并把 library 根下 resources/*.md 移入 notes/。"""
    base = memory_store.member_dir(space_dir, user_id)
    resources = os.path.join(base, "resources")
    moved: dict[str, str] = {}
    try:
        names = sorted(os.listdir(resources))
    except FileNotFoundError:
        names = []
    notes = os.path.join(resources, "notes")
    os.makedirs(notes, exist_ok=True)
    for name in names:
        full = os.path.join(resources, name)
        if not name.endswith(".md") or not os.path.isfile(full):
            continue
        target = os.path.join(notes, name)
        if os.path.exists(target):
            target = _renumber(target, ".md")
        os.rename(full, target)
        moved[f"resources/{name}"] = os.path.relpath(target, base).replace(os.sep, "/")

    count = 0
    for sub in memory_store.SCAN_SUBDIRS:
        directory = os.path.join(base, *sub.split("/"))
        for path in memory_store._list_markdown(directory):
            try:
                with open(path, "r", encoding="utf-8") as handle:
                    raw = handle.read()
            except OSError:
                continue
            for old, new in moved.items():
                raw = raw.replace(old, new)
            meta, body = memory_store.parse_frontmatter(raw)
            meta["layer"] = "self"
            meta["author"] = user_id
            meta["authorName"] = user_name
            meta.setdefault("type", memory_store._normalize_type(meta.get("type"),
                                                                 os.path.relpath(path, base)))
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(memory_store.render_frontmatter(meta, body))
            count += 1
    return count


def migrate(data_root: str, apply: bool) -> dict[str, Any]:
    data_root = os.path.abspath(os.path.expanduser(data_root))
    registry_path = os.path.join(data_root, "users.json")
    if not os.path.isfile(registry_path):
        raise SystemExit(f"找不到旧注册表：{registry_path}")
    old = _read_registry(registry_path)
    users = [user for user in old.get("users", []) if user.get("id") and user.get("name")]
    if not users:
        raise SystemExit("users.json 里没有用户，无需迁移")
    # 新模型：用户 ID 就是用户名（同时作为 user/<username>/ 目录名）。
    # 旧 users/<id>/ 目录名记在 legacyId 里，仅用于定位待搬迁的源目录。
    seen_names: set[str] = set()
    for user in users:
        legacy_id = str(user["id"])
        username = clean_username(user.get("name"))
        if username.lower() in seen_names:
            raise SystemExit(f"users.json 里存在重复用户名（忽略大小写）：{username}")
        seen_names.add(username.lower())
        user["legacyId"] = legacy_id
        user["id"] = username
        user["name"] = username
    admins = [user for user in users if user.get("role") == "admin"]
    if not admins:
        raise SystemExit("旧注册表里没有 admin，无法确定根目录记忆归属")
    admin = admins[0]

    report: dict[str, Any] = {
        "dataRoot": data_root,
        "users": len(users),
        "spaces": len(users),
        "keys": sum(1 for user in users if user.get("tokenHash")),
        "rootMemoryTo": None,
        "planned": [],
    }
    space_ids: dict[str, str] = {}
    for user in users:
        space_ids[user["id"]] = "sp_" + os.urandom(8).hex()

    # 预检目录
    for user in users:
        source = os.path.join(data_root, "users", user["legacyId"])
        report["planned"].append({"user": user["name"], "from": source,
                                  "space": space_ids[user["id"]]})
    root_items = [name for name in ROOT_MEMORY_ITEMS
                  if os.path.exists(os.path.join(data_root, name))]
    if not apply:
        report["rootMemoryTo"] = f"spaces/{space_ids[admin['id']]}/user/{admin['id']}"
        report["rootItems"] = root_items
        return report

    db.init_db(data_root)
    moved: list[tuple[str, str]] = []
    space_views: dict[str, dict[str, Any]] = {}

    def space_view(user: dict[str, Any]) -> dict[str, Any]:
        sid = space_ids[user["id"]]
        view = {"id": sid, "name": f"{user['name']} 的空间", "ownerUserId": user["id"],
                "status": "active", "storageMode": "managed",
                "storagePath": f"spaces/{sid}", "settings": {}}
        space_views[sid] = view
        return view

    try:
        # 1) 搬用户目录到空间 user/<uid>/（先移目录，后提交 DB）
        for user in users:
            view = space_view(user)
            space_dir = os.path.join(data_root, "spaces", view["id"])
            os.makedirs(space_dir, exist_ok=True)
            target = memory_store.member_dir(space_dir, user["id"])
            source = os.path.join(data_root, "users", user["legacyId"])
            if os.path.isdir(source):
                _move(source, target)
                moved.append((source, target))
            storage.ensure_space_dir(view, data_root, list(space_views.values()))
            storage.ensure_member_dir(space_dir, user["id"])
        try:
            os.rmdir(os.path.join(data_root, "users"))
        except OSError:
            pass

        # 2) 根目录旧单库记忆并入管理员个人层
        admin_view = space_view(admin)
        admin_space_dir = os.path.join(data_root, "spaces", admin_view["id"])
        admin_member = memory_store.member_dir(admin_space_dir, admin["id"])
        storage.ensure_member_dir(admin_space_dir, admin["id"])
        for name in root_items:
            source = os.path.join(data_root, name)
            target = os.path.join(admin_member, name)
            if name == "MEMORY.md":
                continue  # 总览会重建
            _move_merge(source, target)
            moved.append((source, target))
        report["rootMemoryTo"] = os.path.relpath(admin_member, data_root).replace(os.sep, "/")

        # 3) 已搬入的旧条目补 author/layer，note 归位
        annotated = 0
        for user in users:
            view = space_views[space_ids[user["id"]]]
            space_dir = os.path.join(data_root, "spaces", view["id"])
            annotated += _annotate(space_dir, user["id"], user["name"])
        report["annotated"] = annotated

        # 4) 单事务写注册表
        with db.write_tx(data_root) as conn:
            now = iso_now()
            for user in users:
                conn.execute(
                    "INSERT INTO users(id, name, nickname, role, password_hash, status, "
                    "created_at, updated_at) VALUES(?,?,?,?,?, 'active', ?, ?)",
                    (user["id"], user["name"], user.get("nickname") or user["name"],
                     user.get("role") or "user", str(user.get("passwordHash") or ""), now, now))
            for user in users:
                view = space_views[space_ids[user["id"]]]
                conn.execute(
                    "INSERT INTO spaces(id, name, owner_user_id, status, storage_mode, storage_path, "
                    "settings_json, created_at, updated_at) VALUES(?,?,?, 'active', 'managed', ?, '{}', ?, ?)",
                    (view["id"], view["name"], user["id"], view["storagePath"], now, now))
                conn.execute(
                    "INSERT INTO space_members(space_id, user_id, role, memory_access, joined_at, invited_by) "
                    "VALUES(?,?, 'owner', 'all', ?, NULL)",
                    (view["id"], user["id"], now))
                token_hash = str(user.get("tokenHash") or "")
                if token_hash:
                    key_id = "key_" + os.urandom(6).hex()
                    conn.execute(
                        "INSERT INTO api_keys(id, name, owner_user_id, key_hash, key_hint, status, "
                        "created_at) VALUES(?,?,?,?,?, 'active', ?)",
                        (key_id, "迁移自旧 token", user["id"], token_hash,
                         "sgm_legacy_…", now))
                    conn.execute(
                        "INSERT INTO api_key_grants(key_id, space_id, permission, created_at) "
                        "VALUES(?,?, 'write', ?)", (key_id, view["id"], now))
            db.set_meta(conn, "legacy_migrated", "1")
            db.set_meta(conn, "legacy_migrated_at", now)

        # 5) 重建总览 + 旧注册表改名
        for user in users:
            view = space_views[space_ids[user["id"]]]
            space_dir = os.path.join(data_root, "spaces", view["id"])
            memory_store.render_overview(space_dir, "self", user["id"])
            memory_store.render_overview(space_dir, "space", None)
        os.replace(registry_path, registry_path + ".migrated")
        report["migratedAt"] = iso_now()
        report["registryBackup"] = registry_path + ".migrated"
    except Exception:
        for source, target in reversed(moved):
            try:
                _move(target, source)
            except OSError:
                pass
        raise
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="迁移旧 users.json / users/<id>/ 到记忆空间模型")
    parser.add_argument("--data-dir", required=True, help="数据目录（data_root）")
    parser.add_argument("--apply", action="store_true", help="真正执行；缺省只做 dry-run")
    parser.add_argument("--dry-run", action="store_true", help="只报告，不改动（默认）")
    args = parser.parse_args(argv)
    apply = bool(args.apply) and not bool(args.dry_run)
    try:
        report = migrate(args.data_dir, apply)
    except SystemExit:
        raise
    except Exception as error:  # noqa: BLE001 - CLI
        print(f"迁移失败：{error}", file=sys.stderr)
        return 1
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if not apply:
        print("\n这是 dry-run。确认无误后加 --apply（务必先停服务并备份数据目录）。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
