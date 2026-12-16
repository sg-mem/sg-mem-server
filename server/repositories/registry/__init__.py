"""注册表：用户、空间、成员、密钥、授权与审计（runtime.db）。"""

from __future__ import annotations

from .types import (  # noqa: F401


    ADMIN_ROLES, GRANT_PERMISSIONS, MEMORY_ACCESS, SPACE_ROLES, USER_ROLES, WRITER_ROLES,
)
from .common import (  # noqa: F401
    clean_username, force_memory_access, hash_password, hash_secret, iso_now, new_key_id,
    new_space_id, new_token, role_can_manage, role_can_write, verify_password_hash,
)
from .audit import (  # noqa: F401
    audit, list_audit, stats,
)
from .spaces import (  # noqa: F401
    all_spaces, count_spaces_for_user, create_space, get_space, list_spaces, mark_trashed,
    purge_space, restore_space, update_space,
)
from .users import (  # noqa: F401
    change_password, create_user, delete_user, get_user, get_user_by_name, list_users,
    set_user_locale, set_user_nickname, set_user_role, set_user_status, touch_login,
    verify_password,
)
from .members import (  # noqa: F401
    add_member, list_members, member_of, remove_member, transfer_owner, update_member,
)
from .keys import (  # noqa: F401
    create_key, list_keys, rename_key, reveal_key, revoke_key, rotate_key, touch_key,
    update_key_grants, verify_key,
)

__all__ = [
    "ADMIN_ROLES",
    "GRANT_PERMISSIONS",
    "MEMORY_ACCESS",
    "SPACE_ROLES",
    "USER_ROLES",
    "WRITER_ROLES",
    "clean_username",
    "force_memory_access",
    "hash_password",
    "hash_secret",
    "iso_now",
    "new_key_id",
    "new_space_id",
    "new_token",
    "role_can_manage",
    "role_can_write",
    "audit",
    "list_audit",
    "stats",
    "all_spaces",
    "count_spaces_for_user",
    "create_space",
    "get_space",
    "list_spaces",
    "mark_trashed",
    "purge_space",
    "restore_space",
    "update_space",
    "change_password",
    "set_user_locale",
    "create_user",
    "delete_user",
    "get_user",
    "get_user_by_name",
    "list_users",
    "set_user_role",
    "set_user_status",
    "touch_login",
    "set_user_nickname",
    "verify_password",
    "verify_password_hash",
    "add_member",
    "list_members",
    "member_of",
    "remove_member",
    "transfer_owner",
    "update_member",
    "create_key",
    "list_keys",
    "reveal_key",
    "rename_key",
    "revoke_key",
    "rotate_key",
    "touch_key",
    "update_key_grants",
    "verify_key",
]
