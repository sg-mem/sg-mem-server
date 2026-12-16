#!/usr/bin/env python3
"""一次性迁移：把已有用户的内部 ID 统一为不可变用户名。

旧版本的用户 ID 是 ``slug-随机后缀``（如 ``admin-7539ca``），空间里落盘成
``user/admin-7539ca/...``。现在用户名全局唯一且创建后不可修改，因此用户 ID
直接使用用户名。本工具会同步：

- ``runtime.db`` 的 ``users.id``，以及空间 owner / 成员 / key / 审计 / 会话 / 技能用量引用；
- 各空间（含回收站、空间备份）的 ``user/<uid>/`` 目录 → ``user/<username>/``；
- 记忆 Markdown frontmatter 中的 ``author`` / ``sharedBy`` 与 ``user/<uid>/...`` URI；
- 捕获 JSONL 记录的 ``author``、技能/捕获元数据里的 ``ownerUserId`` 与证据 URI。

用法（**必须先停服务**）::

    python3 -m server.tools.migrate_usernames --data-dir ~/sg-mem --dry-run
    python3 -m server.tools.migrate_usernames --data-dir ~/sg-mem --apply

apply 前会自动备份 ``runtime.db``；迁移结束后会写一份映射记录。重复执行是幂等的
（已迁移的用户 ID == 用户名，不再产生映射）。
"""

from __future__ import annotations

import argparse
import datetime
import json
import os
import re
import secrets
import sqlite3
import sys
from typing import Any

from server.repositories import db
from server.repositories.registry.common import clean_username


def _iso_now() -> str:
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def _load_mapping(conn: sqlite3.Connection) -> dict[str, str]:
    rows = conn.execute("SELECT id, name FROM users ORDER BY created_at").fetchall()
    existing_ids = {str(row["id"]) for row in rows}
    lowered_names = [str(row["name"]).strip().lower() for row in rows]
    if len(set(lowered_names)) != len(lowered_names):
        raise SystemExit("存在仅大小写不同的用户名，无法自动映射为用户名 ID，请先人工处理")
    mapping: dict[str, str] = {}
    for row in rows:
        old = str(row["id"])
        if old != os.path.basename(old) or old in {"", ".", ".."}:
            raise SystemExit(f"旧用户 ID 不安全，拒绝自动迁移：{old!r}")
        name = clean_username(row["name"])
        if name != str(row["name"]):
            raise SystemExit(f"用户名首尾有空白或格式不合法，请先人工处理：{row['name']!r}")
        if old != name:
            mapping[old] = name
    for old, new in mapping.items():
        if new in existing_ids:
            raise SystemExit(
                f"用户名 {new!r} 与另一个已有用户 ID 冲突（old={old}），请先人工处理")
    return mapping


def _abs_under(data_root: str, rel: str) -> str:
    root_real = os.path.realpath(data_root)
    full = os.path.realpath(os.path.join(root_real, *str(rel).replace("\\", "/").split("/")))
    if full != root_real and not full.startswith(root_real + os.sep):
        raise SystemExit(f"空间路径越出数据目录：{rel}")
    return full


def _collect_roots(conn: sqlite3.Connection, data_root: str) -> list[str]:
    """需要处理的磁盘根目录：当前空间、回收站里的空间、每个空间的历史备份。"""
    roots: set[str] = set()
    rows = conn.execute(
        "SELECT status, storage_path, trashed_to FROM spaces").fetchall()
    for row in rows:
        rel = row["trashed_to"] if row["status"] == "trashed" and row["trashed_to"] \
            else row["storage_path"]
        if not rel:
            continue
        full = _abs_under(data_root, str(rel))
        if os.path.isdir(full):
            roots.add(full)
    backups = os.path.join(os.path.realpath(data_root), "backups")
    if os.path.isdir(backups):
        for space_name in sorted(os.listdir(backups)):
            space_dir = os.path.join(backups, space_name)
            if not os.path.isdir(space_dir) or os.path.islink(space_dir):
                continue
            for backup_name in sorted(os.listdir(space_dir)):
                backup_dir = os.path.join(space_dir, backup_name)
                if os.path.isdir(backup_dir) and not os.path.islink(backup_dir):
                    roots.add(os.path.realpath(backup_dir))
    return sorted(roots)


def _plan_renames(roots: list[str], mapping: dict[str, str]) -> list[tuple[str, str]]:
    plan: list[tuple[str, str]] = []
    for root in roots:
        user_root = os.path.join(root, "user")
        if not os.path.isdir(user_root):
            continue
        for old, new in sorted(mapping.items()):
            source = os.path.join(user_root, old)
            target = os.path.join(user_root, new)
            if not os.path.isdir(source):
                continue
            if os.path.islink(source):
                raise SystemExit(f"不迁移符号链接目录：{source}")
            if os.path.exists(target):
                raise SystemExit(f"目标目录已存在，拒绝覆盖/合并：{target}")
            plan.append((source, target))
    return plan


_FRONT_FIELD_RE = re.compile(r"^(author|sharedBy):\s*(.*?)\s*$")


def _rewrite_frontmatter_text(text: str, mapping: dict[str, str]) -> tuple[str, bool]:
    """只动 frontmatter：身份字段取精确值，其它行里的 user/<uid>/ URI 改前缀。"""
    if not text.startswith("---\n"):
        return text, False
    end = text.find("\n---\n", 4)
    if end == -1:
        return text, False
    lines = text[:end].split("\n")
    changed = False
    for index in range(1, len(lines)):
        line = lines[index]
        for old, new in mapping.items():
            old_prefix = f"user/{old}/"
            if old_prefix in line:
                line = line.replace(old_prefix, f"user/{new}/")
                changed = True
        match = _FRONT_FIELD_RE.match(line)
        if match:
            raw = match.group(2).strip()
            value = raw[1:-1] if (len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in "\"'") \
                else raw
            if value in mapping:
                line = f"{match.group(1)}: {json.dumps(mapping[value], ensure_ascii=False)}"
                changed = True
        lines[index] = line
    if not changed:
        return text, False
    return "\n".join(lines) + text[end:], True


def _rewrite_json_value(value: Any, mapping: dict[str, str]) -> tuple[Any, bool]:
    if isinstance(value, dict):
        changed = False
        out: dict[str, Any] = {}
        for key, item in value.items():
            new_item, item_changed = _rewrite_json_value(item, mapping)
            out[key] = new_item
            changed = changed or item_changed
        return out, changed
    if isinstance(value, list):
        changed = False
        items: list[Any] = []
        for item in value:
            new_item, item_changed = _rewrite_json_value(item, mapping)
            items.append(new_item)
            changed = changed or item_changed
        return items, changed
    if isinstance(value, str):
        if value in mapping:
            return mapping[value], True
        for old, new in mapping.items():
            prefix = f"user/{old}/"
            if value.startswith(prefix):
                return f"user/{new}/" + value[len(prefix):], True
    return value, False


def _rewrite_capture_jsonl(text: str, mapping: dict[str, str]) -> tuple[str, bool]:
    changed = False
    out: list[str] = []
    for line in text.splitlines(keepends=True):
        stripped = line.strip()
        if not stripped:
            out.append(line)
            continue
        try:
            record = json.loads(stripped)
        except json.JSONDecodeError:
            out.append(line)
            continue
        author = record.get("author") if isinstance(record, dict) else None
        if isinstance(author, str) and author in mapping:
            record["author"] = mapping[author]
            newline = "\n" if line.endswith("\n") else ""
            out.append(json.dumps(record, ensure_ascii=False) + newline)
            changed = True
        else:
            out.append(line)
    return ("".join(out), True) if changed else (text, False)


def _classify(root: str, path: str) -> str | None:
    name = os.path.basename(path)
    parts = os.path.relpath(path, root).split(os.sep)
    if name.endswith(".md"):
        return "markdown"
    if name.endswith(".jsonl") and "captures" in parts:
        return "capture"
    if name == "meta.json" and "skills" in parts:
        return "json"
    if name.endswith(".meta.json") and "captures" in parts:
        return "json"
    return None


def _process_file(path: str, kind: str, mapping: dict[str, str], *,
                  write: bool) -> bool:
    try:
        with open(path, "r", encoding="utf-8") as handle:
            text = handle.read()
    except (OSError, UnicodeDecodeError):
        return False
    if kind == "markdown":
        new_text, changed = _rewrite_frontmatter_text(text, mapping)
    elif kind == "capture":
        new_text, changed = _rewrite_capture_jsonl(text, mapping)
    else:
        try:
            payload = json.loads(text)
        except json.JSONDecodeError:
            return False
        changed_payload, changed = _rewrite_json_value(payload, mapping)
        new_text = json.dumps(changed_payload, ensure_ascii=False) if changed else text
    if not changed:
        return False
    if write:
        temp_path = f"{path}.username-migration-tmp"
        with open(temp_path, "w", encoding="utf-8") as handle:
            handle.write(new_text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_path, path)
    return True


def _walk_files(roots: list[str]):
    for root in roots:
        for directory, dirnames, names in os.walk(root, followlinks=False):
            dirnames[:] = sorted(
                name for name in dirnames
                if not os.path.islink(os.path.join(directory, name))
            )
            for name in sorted(names):
                path = os.path.join(directory, name)
                if os.path.islink(path) or not os.path.isfile(path):
                    continue
                kind = _classify(root, path)
                if kind is not None:
                    yield path, kind


def _backup_database(data_root: str) -> str:
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    target = os.path.join(data_root, f"runtime.db.bak-username-{stamp}")
    source = sqlite3.connect(db.db_path(data_root))
    destination = sqlite3.connect(target)
    try:
        source.backup(destination)
    finally:
        destination.close()
        source.close()
    try:
        os.chmod(target, 0o600)
    except OSError:
        pass
    return target


def _update_references(conn: sqlite3.Connection, mapping: dict[str, str]) -> None:
    rows = conn.execute("SELECT * FROM users").fetchall()
    for old, new in mapping.items():
        row = next((item for item in rows if item["id"] == old), None)
        if row is None:
            raise SystemExit(f"迁移过程中用户消失：{old}")
        # users.name 有 UNIQUE 约束：先把旧行的用户名改成临时名，腾出名字后再插入新 ID 的行。
        temp_name = f"__migrating__{old}__{secrets.token_hex(4)}"
        conn.execute("UPDATE users SET name = ? WHERE id = ?", (temp_name, old))
        columns = [key for key in row.keys() if key != "id"]
        placeholders = ",".join("?" for _ in columns)
        conn.execute(
            f"INSERT INTO users(id,{','.join(columns)}) VALUES(?,{placeholders})",
            (new, *(row[key] for key in columns)),
        )
        conn.execute("UPDATE spaces SET owner_user_id=? WHERE owner_user_id=?", (new, old))
        conn.execute("UPDATE space_members SET user_id=? WHERE user_id=?", (new, old))
        conn.execute("UPDATE api_keys SET owner_user_id=? WHERE owner_user_id=?", (new, old))
        conn.execute("UPDATE audit_events SET actor_user_id=? WHERE actor_user_id=?", (new, old))
        conn.execute("UPDATE audit_events SET target=? WHERE target=?", (new, old))
        conn.execute("UPDATE agent_sessions SET user_id=? WHERE user_id=?", (new, old))
        conn.execute("UPDATE skill_usage SET user_id=? WHERE user_id=?", (new, old))
        conn.execute("UPDATE skill_usage SET skill_owner_id=? WHERE skill_owner_id=?", (new, old))
        conn.execute("DELETE FROM users WHERE id=?", (old,))


def migrate(data_root: str, apply: bool) -> dict[str, Any]:
    data_root = os.path.abspath(os.path.expanduser(data_root))
    db.init_db(data_root)
    with db.connection(data_root) as conn:
        mapping = _load_mapping(conn)
        roots = _collect_roots(conn, data_root)
    report: dict[str, Any] = {
        "dataRoot": data_root,
        "mapping": mapping,
        "roots": len(roots),
        "renamedDirs": [],
        "files": 0,
    }
    if not mapping:
        report["note"] = "所有用户 ID 已等于用户名，无需迁移"
        return report

    renames = _plan_renames(roots, mapping)
    report["renamedDirs"] = [
        {"from": os.path.relpath(source, data_root), "to": os.path.relpath(target, data_root)}
        for source, target in renames
    ]
    report["roots"] = len(roots)

    if not apply:
        changed_files = sum(
            1 for path, kind in _walk_files(roots)
            if _process_file(path, kind, mapping, write=False)
        )
        report["files"] = changed_files
        return report

    backup = _backup_database(data_root)
    report["dbBackup"] = backup
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    journal_path = os.path.join(data_root, f"username-migration-{stamp}.json")
    done_renames: list[tuple[str, str]] = []
    changed_files: list[tuple[str, str]] = []
    try:
        for source, target in renames:
            os.rename(source, target)
            done_renames.append((source, target))
        # 先重命名目录，再处理内容；失败时逆序还原。
        for path, kind in _walk_files(roots):
            if _process_file(path, kind, mapping, write=True):
                changed_files.append((path, kind))
        with db.write_tx(data_root) as conn:
            _update_references(conn, mapping)
    except Exception:
        inverse = {new: old for old, new in mapping.items()}
        for path, kind in reversed(changed_files):
            try:
                _process_file(path, kind, inverse, write=True)
            except Exception:  # noqa: BLE001 - 回滚尽力而为
                pass
        for source, target in reversed(done_renames):
            try:
                os.rename(target, source)
            except OSError:
                pass
        raise
    with open(journal_path, "w", encoding="utf-8") as handle:
        json.dump({
            "createdAt": _iso_now(),
            "mapping": mapping,
            "renamedDirs": report["renamedDirs"],
            "files": len(changed_files),
            "dbBackup": backup,
        }, handle, ensure_ascii=False, indent=2)
    report["files"] = len(changed_files)
    report["journal"] = journal_path
    report["migratedAt"] = _iso_now()
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="把已有用户 ID 迁移为不可变用户名")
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
