"""测试夹具：临时 data_root、管理员/空间/key、TestClient。"""

from __future__ import annotations

import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import registry  # noqa: E402
import setup  # noqa: E402
import storage  # noqa: E402
from app import create_app  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

ADMIN_NAME = "root"
ADMIN_PASSWORD = "root-pass-123"


def make_config(tmpdir: str, **overrides) -> dict:
    data = os.path.join(tmpdir, "data")
    config = {
        "host": "127.0.0.1",
        "port": 0,
        "data_dir": data,
        "embedding": {},
        "llm": {},
        "agent": {},
        "capture": {"enabled": True},
        "trash": {"enabled": True, "path": "trash", "retentionDays": 30, "autoPurge": True},
        "spaces": {"maxPerUser": 0, "defaultMemoryAccess": "self"},
        "auth": {"sessionTtlHours": 8, "minPasswordLength": 6},
        "defaults": {},
    }
    config.update(overrides)
    os.makedirs(data, exist_ok=True)
    os.environ["SG_MEM_CONFIG_DIR"] = os.path.join(tmpdir, "config")
    return config


def bootstrap(config: dict, name: str = ADMIN_NAME,
              password: str = ADMIN_PASSWORD) -> dict:
    result = setup.bootstrap_admin(config, name, password)
    if not result.get("ok"):
        raise RuntimeError(result.get("message"))
    return result


def make_app(config: dict) -> TestClient:
    return TestClient(create_app(config))


def login(client: TestClient, name: str = ADMIN_NAME,
          password: str = ADMIN_PASSWORD) -> dict:
    response = client.post("/admin/api/auth/login", json={"name": name, "password": password})
    if response.status_code != 200 or not response.json().get("ok"):
        raise RuntimeError(f"登录失败：{response.status_code} {response.text}")
    return response.json()


def create_user_with_member(config: dict, name: str, space_id: str | None = None,
                            role: str = "writer", memory_access: str = "self",
                            password: str = "user-pass-123") -> dict:
    created = registry.create_user(config["data_dir"], name, "user", password=password,
                                   with_space=False)
    user = created["user"]
    space_id = space_id or registry.list_spaces(config["data_dir"], user_id=user["id"],
                                                view="mine")[0]["id"]
    registry.add_member(config["data_dir"], space_id, user["id"], role=role,
                        memory_access=memory_access)
    space = registry.get_space(config["data_dir"], space_id)
    space_dir = storage.ensure_space_dir(space, config["data_dir"],
                                         registry.all_spaces(config["data_dir"]))
    storage.ensure_member_dir(space_dir, user["id"])
    created["spaceId"] = space_id
    created["space"] = space
    return created


def make_key(config: dict, space_id: str, owner_id: str | None = None,
             permission: str = "write", name: str = "test key") -> dict:
    owner = owner_id or registry.list_users(config["data_dir"])[0]["id"]
    return registry.create_key(config["data_dir"], owner, name,
                               [{"spaceId": space_id, "permission": permission}])


def bootstrap_client(tmpdir: str) -> tuple[dict, TestClient, dict, str]:
    """返回 (config, client, admin_user, space_id)。"""
    config = make_config(tmpdir)
    admin = bootstrap(config)
    client = make_app(config)
    login(client)
    space_id = admin["space"]["id"]
    return config, client, admin["user"], space_id


class TempData:
    def __init__(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.config = make_config(self.tmp.name)

    def cleanup(self) -> None:
        self.tmp.cleanup()
