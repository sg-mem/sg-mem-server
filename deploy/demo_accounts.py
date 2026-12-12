#!/usr/bin/env python3
"""创建/刷新自测专用账号（demo / demo-client），不碰业务账号。

- ``demo``：role=admin，用于 ``/admin`` 登录、admin API；
- ``demo-client``：role=user，带 API key，用于 ``/api/v1/*``、``/mcp``；
- 密码/key 写到 ``~/.sg-mem/demo-accounts.json``（0600，不属于仓库、不属于记忆库），
  每次运行会重置密码并轮换 client key。

    python3 deploy/demo_accounts.py --data-dir ~/sg-mem
    python3 deploy/demo_accounts.py --data-dir ~/sg-mem --server http://192.168.4.107:31799 --show
"""

from __future__ import annotations

import argparse
import json
import os
import secrets
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "server"))

import db  # noqa: E402
import registry  # noqa: E402
import storage  # noqa: E402

ADMIN_NAME = "demo"
CLIENT_NAME = "demo-client"
KEY_NAME = "demo-client"


def default_credentials_path() -> str:
    return os.path.join(os.path.expanduser("~"), ".sg-mem", "demo-accounts.json")


def _ensure_space(user: dict) -> dict:
    spaces = registry.list_spaces(_DATA_ROOT, user_id=user["id"], view="mine")
    for space in spaces:
        if space["status"] == "active":
            return space
    return registry.create_space(_DATA_ROOT, user["id"], f"{user['name']} 的空间")


def ensure_accounts(data_dir: str, server: str = "") -> dict:
    """创建或刷新 demo 账号，返回可序列化的凭据（含明文密码/key）。"""
    global _DATA_ROOT
    _DATA_ROOT = data_dir
    db.init_db(data_dir)

    admin_password = "demo-" + secrets.token_urlsafe(12)
    admin = registry.get_user_by_name(data_dir, ADMIN_NAME)
    if admin is None:
        created = registry.create_user(data_dir, ADMIN_NAME, "admin", password=admin_password)
        admin = created["user"]
        space = created.get("space")
        if space:
            space_dir = storage.ensure_space_dir(space, data_dir, registry.all_spaces(data_dir))
            storage.ensure_member_dir(space_dir, admin["id"])
    else:
        if admin["role"] != "admin":
            registry.set_user_role(data_dir, admin["id"], "admin")
        registry.change_password(data_dir, admin["id"], admin_password)

    client_password = "demo-client-" + secrets.token_urlsafe(10)
    client = registry.get_user_by_name(data_dir, CLIENT_NAME)
    if client is None:
        created = registry.create_user(data_dir, CLIENT_NAME, "user", password=client_password)
        client = created["user"]
        space = created.get("space") or _ensure_space(client)
    else:
        registry.change_password(data_dir, client["id"], client_password)
        space = _ensure_space(client)
    space_dir = storage.ensure_space_dir(space, data_dir, registry.all_spaces(data_dir))
    storage.ensure_member_dir(space_dir, client["id"])

    # 轮换：撤销旧 key，新建一把只关联该用户初始空间的 write key。
    for key in registry.list_keys(data_dir, owner_id=client["id"], status="active"):
        if key["name"] == KEY_NAME:
            registry.revoke_key(data_dir, key["id"])
    created_key = registry.create_key(data_dir, client["id"], KEY_NAME,
                                      [{"spaceId": space["id"], "permission": "write"}])

    return {
        "server": server,
        "note": "sg-mem 自测专用账号（非业务账号），由 deploy/demo_accounts.py 生成。",
        "admin": {"name": ADMIN_NAME, "password": admin_password},
        "client": {
            "name": CLIENT_NAME,
            "id": client["id"],
            "token": created_key["token"],
            "password": client_password,
            "spaceId": space["id"],
        },
    }


_DATA_ROOT = ""


def write_credentials(payload: dict, path: str) -> str:
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2)
    os.chmod(path, 0o600)
    return path


def read_credentials(path: str | None = None) -> dict:
    path = path or default_credentials_path()
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="创建/刷新 sg-mem 自测账号")
    parser.add_argument("--data-dir", default=os.path.expanduser("~/sg-mem"))
    parser.add_argument("--server", default="", help="仅写进凭据文件，便于对照")
    parser.add_argument("--out", default=default_credentials_path())
    parser.add_argument("--show", action="store_true", help="只显示账号名与凭据路径，不打印密码")
    args = parser.parse_args(argv)

    if args.show:
        try:
            payload = read_credentials(args.out)
        except OSError:
            print(f"还没有凭据文件：{args.out}", file=sys.stderr)
            return 1
        print(f"凭据文件：{args.out}")
        print(f"管理员：{payload['admin']['name']}")
        print(f"客户端：{payload['client']['name']}（空间 {payload['client'].get('spaceId', '-')}）")
        return 0

    payload = ensure_accounts(args.data_dir, args.server)
    path = write_credentials(payload, args.out)
    print(f"已创建/刷新自测账号，凭据写入：{path}")
    print(f"管理员：{payload['admin']['name']}（密码见文件）")
    print(f"客户端：{payload['client']['name']}（key 见文件，空间 {payload['client']['spaceId']}）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
