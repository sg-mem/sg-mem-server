"""注册表：用户/空间/成员/密钥/授权级联。"""

from __future__ import annotations

import tempfile

import unittest

from server.core.errors import ApiError
from server.repositories import db
from server.repositories import registry
from server.tests.support import make_config


class RegistryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.config = make_config(self.tmp.name)
        self.dir = self.config["data_dir"]
        db.init_db(self.dir)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_create_user_creates_initial_space_and_owner(self) -> None:
        created = registry.create_user(self.dir, "alice", "user", "alice-pass-123")
        user = created["user"]
        space = created["space"]
        self.assertTrue(space["id"].startswith("sp_"))
        self.assertEqual(space["ownerUserId"], user["id"])
        member = registry.member_of(self.dir, space["id"], user["id"])
        self.assertEqual(member["role"], "owner")
        self.assertEqual(member["memoryAccess"], "all")

    def test_duplicate_name_rejected(self) -> None:
        registry.create_user(self.dir, "dup")
        with self.assertRaises(ApiError) as raised:
            registry.create_user(self.dir, "dup")
        self.assertEqual(raised.exception.code, "conflict")

    def test_user_id_equals_username_and_rejects_unsafe_names(self) -> None:
        user = registry.create_user(self.dir, "safe-user", "user", "safe-pass-123")["user"]
        self.assertEqual(user["id"], "safe-user")
        for bad in ("bad name", "bad/name", "bad\\name", "..", "x" * 65):
            with self.assertRaises(ApiError) as raised:
                registry.create_user(self.dir, bad, "user", "bad-pass-123")
            self.assertEqual(raised.exception.code, "invalid_argument")

    def test_username_global_unique_and_nickname_editable(self) -> None:
        created = registry.create_user(self.dir, "Alice", "user", "alice-pass-123",
                                       nickname="小艾")
        user = created["user"]
        self.assertEqual(user["name"], "Alice")
        self.assertEqual(user["nickname"], "小艾")
        # 全局唯一：大小写不同也算重复。
        with self.assertRaises(ApiError) as raised:
            registry.create_user(self.dir, "alice")
        self.assertEqual(raised.exception.code, "conflict")
        # 昵称可改、用户名不变；清空昵称回退为用户名。
        updated = registry.set_user_nickname(self.dir, user["id"], "艾丽丝")
        self.assertEqual(updated["user"]["nickname"], "艾丽丝")
        self.assertEqual(updated["user"]["name"], "Alice")
        fallback = registry.set_user_nickname(self.dir, user["id"], "")
        self.assertEqual(fallback["user"]["nickname"], "Alice")

    def test_password_hash_is_pbkdf2_and_legacy_upgrades_on_login(self) -> None:
        created = registry.create_user(self.dir, "hash-user", "user", "hash-pass-123")
        user_id = created["user"]["id"]
        with db.connection(self.dir) as conn:
            stored = conn.execute("SELECT password_hash FROM users WHERE id = ?",
                                  (user_id,)).fetchone()["password_hash"]
        self.assertTrue(stored.startswith("pbkdf2_sha256$"))
        self.assertNotEqual(stored, registry.hash_secret("hash-pass-123"))
        # 旧版裸 SHA-256 仍能登录，并在成功后升级。
        legacy = registry.hash_secret("hash-pass-123")
        with db.write_tx(self.dir) as conn:
            conn.execute("UPDATE users SET password_hash = ? WHERE id = ?", (legacy, user_id))
        self.assertIsNotNone(registry.verify_password(self.dir, "hash-user", "hash-pass-123"))
        with db.connection(self.dir) as conn:
            upgraded = conn.execute("SELECT password_hash FROM users WHERE id = ?",
                                    (user_id,)).fetchone()["password_hash"]
        self.assertTrue(upgraded.startswith("pbkdf2_sha256$"))
        self.assertIsNotNone(registry.verify_password(self.dir, "hash-user", "hash-pass-123"))

    def test_password_login_any_role(self) -> None:
        registry.create_user(self.dir, "boss", "admin", "boss-pass-123")
        registry.create_user(self.dir, "worker", "user", "worker-pass-123")
        self.assertIsNotNone(registry.verify_password(self.dir, "boss", "boss-pass-123"))
        self.assertIsNotNone(registry.verify_password(self.dir, "worker", "worker-pass-123"))
        self.assertIsNone(registry.verify_password(self.dir, "worker", "wrong"))

    def test_key_requires_grant_and_cannot_exceed_role(self) -> None:
        owner = registry.create_user(self.dir, "owner", "user", "owner-pass-123")["user"]
        space = registry.list_spaces(self.dir, user_id=owner["id"], view="mine")[0]
        reader = registry.create_user(self.dir, "reader", "user", "reader-pass-123",
                                      with_space=False)["user"]
        registry.add_member(self.dir, space["id"], reader["id"], "reader")
        with self.assertRaises(ApiError):
            registry.create_key(self.dir, reader["id"], "x", [])
        with self.assertRaises(ApiError):
            registry.create_key(self.dir, reader["id"], "x",
                                [{"spaceId": space["id"], "permission": "write"}])
        created = registry.create_key(self.dir, reader["id"], "read-key",
                                      [{"spaceId": space["id"], "permission": "read"}])
        verified = registry.verify_key(self.dir, created["token"])
        self.assertEqual(verified["grants"][space["id"]], "read")

    def test_key_expiry_and_revoke(self) -> None:
        user = registry.create_user(self.dir, "k", "user", "k-pass-123")["user"]
        space = registry.list_spaces(self.dir, user_id=user["id"], view="mine")[0]
        created = registry.create_key(self.dir, user["id"], "short",
                                      [{"spaceId": space["id"], "permission": "read"}],
                                      expires_at="2099-01-01T00:00:00+08:00")
        self.assertIsNotNone(registry.verify_key(self.dir, created["token"]))
        registry.revoke_key(self.dir, created["key"]["id"])
        self.assertIsNone(registry.verify_key(self.dir, created["token"]))

    def test_remove_member_revokes_grants(self) -> None:
        owner = registry.create_user(self.dir, "owner", "user", "owner-pass-123")["user"]
        space = registry.list_spaces(self.dir, user_id=owner["id"], view="mine")[0]
        guest = registry.create_user(self.dir, "guest", "user", "guest-pass-123")["user"]
        registry.add_member(self.dir, space["id"], guest["id"], "writer")
        key = registry.create_key(self.dir, guest["id"], "g",
                                  [{"spaceId": space["id"], "permission": "write"}])
        self.assertIsNotNone(registry.verify_key(self.dir, key["token"]))
        registry.remove_member(self.dir, space["id"], guest["id"])
        self.assertIsNone(registry.verify_key(self.dir, key["token"]))
        self.assertIsNone(registry.member_of(self.dir, space["id"], guest["id"]))

    def test_manager_memory_access_forced_all(self) -> None:
        owner = registry.create_user(self.dir, "o", "user", "o-pass-123")["user"]
        space = registry.list_spaces(self.dir, user_id=owner["id"], view="mine")[0]
        manager = registry.create_user(self.dir, "m", "user", "m-pass-123",
                                       with_space=False)["user"]
        registry.add_member(self.dir, space["id"], manager["id"], "admin",
                            memory_access="self")
        member = registry.member_of(self.dir, space["id"], manager["id"])
        self.assertEqual(member["memoryAccess"], "all")

    def test_delete_user_with_space_rejected(self) -> None:
        user = registry.create_user(self.dir, "own", "user", "own-pass-123")["user"]
        with self.assertRaises(ApiError):
            registry.delete_user(self.dir, user["id"])
        space = registry.list_spaces(self.dir, user_id=user["id"], view="mine")[0]
        registry.mark_trashed(self.dir, space["id"], from_path=space["storagePath"])
        registry.delete_user(self.dir, user["id"])
        self.assertIsNone(registry.get_user(self.dir, user["id"]))

    def test_space_limit(self) -> None:
        user = registry.create_user(self.dir, "limit", "user", "limit-pass-123")["user"]
        with self.assertRaises(ApiError) as raised:
            registry.create_space(self.dir, user["id"], "第二个", max_per_user=1)
        self.assertEqual(raised.exception.code, "space_limit_reached")

    def test_transfer_owner(self) -> None:
        owner = registry.create_user(self.dir, "a", "user", "a-pass-123")["user"]
        space = registry.list_spaces(self.dir, user_id=owner["id"], view="mine")[0]
        other = registry.create_user(self.dir, "b", "user", "b-pass-123")["user"]
        registry.add_member(self.dir, space["id"], other["id"], "writer")
        registry.transfer_owner(self.dir, space["id"], other["id"])
        store = registry.get_space(self.dir, space["id"])
        self.assertEqual(store["ownerUserId"], other["id"])
        self.assertEqual(registry.member_of(self.dir, space["id"], other["id"])["role"], "owner")
        self.assertEqual(registry.member_of(self.dir, space["id"], owner["id"])["role"], "admin")

    def test_password_not_plaintext_and_key_secret_revealable(self) -> None:
        created = registry.create_user(self.dir, "secret", "user", "secret-pass-123")
        user = registry.get_user(self.dir, created["user"]["id"])
        self.assertNotIn("password", user)
        key = registry.create_key(self.dir, user["id"], "k",
                                  [{"spaceId": created["space"]["id"], "permission": "write"}])
        self.assertTrue(key["key"]["canReveal"])
        self.assertNotIn(key["token"], str(key["key"]))
        revealed = registry.reveal_key(self.dir, key["key"]["id"])
        self.assertEqual(revealed["token"], key["token"])
        rotated = registry.rotate_key(self.dir, key["key"]["id"])
        self.assertEqual(registry.reveal_key(self.dir, key["key"]["id"])["token"],
                         rotated["token"])
        self.assertIsNone(registry.verify_key(self.dir, revealed["token"]))
        self.assertIsNotNone(registry.verify_key(self.dir, rotated["token"]))


if __name__ == "__main__":
    unittest.main()
