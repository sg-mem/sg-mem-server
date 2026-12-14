"""角色、权限与可见性常量。"""

from __future__ import annotations


USER_ROLES = ("admin", "user")


SPACE_ROLES = ("owner", "admin", "writer", "reader")


MEMORY_ACCESS = ("self", "all")


GRANT_PERMISSIONS = ("read", "write")


WRITER_ROLES = ("owner", "admin", "writer")


ADMIN_ROLES = ("owner", "admin")
