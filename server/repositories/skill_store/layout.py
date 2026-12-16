"""技能目录与名称：两层根、路径解析、名称校验。"""

from __future__ import annotations

import os
import re


LAYER_SELF = "self"
LAYER_SPACE = "space"
LAYERS = (LAYER_SELF, LAYER_SPACE)

# ASCII slug：小写字母/数字开头结尾，中间可连字符；总长 1–64；不允许连续 ``--``。
NAME_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,62}[a-z0-9])?$")


def normalize_name(text: str) -> str:
    """把标题/模型给的名字归一成合法 slug；归一后不保证合法，需再 ``validate_name``。"""
    lowered = str(text or "").strip().lower()
    slug = re.sub(r"[^a-z0-9]+", "-", lowered).strip("-")
    slug = re.sub(r"-{2,}", "-", slug)
    return slug[:64].strip("-")


def validate_name(name: str) -> bool:
    text = str(name or "")
    if "--" in text or len(text) > 64:
        return False
    return bool(NAME_RE.fullmatch(text))


def _safe_user_id(user_id: str) -> str:
    text = str(user_id or "").strip()
    if text == "" or text != os.path.basename(text) or text in {".", ".."}:
        raise ValueError("非法的用户 id")
    return text


def skills_root(space_dir: str, layer: str, owner_user_id: str | None = None) -> str:
    """返回技能根目录；``self`` 必须带 owner。"""
    if layer == LAYER_SPACE:
        return os.path.join(space_dir, "public", "skills")
    if layer == LAYER_SELF:
        if not owner_user_id:
            raise ValueError("个人技能必须指定 ownerUserId")
        return os.path.join(space_dir, "user", _safe_user_id(owner_user_id), "skills")
    raise ValueError(f"未知技能层：{layer}")


def skill_dir(space_dir: str, layer: str, owner_user_id: str | None, name: str) -> str:
    """技能目录；名称与路径都做校验，防目录穿越。"""
    if not validate_name(name):
        raise ValueError(f"非法的技能名：{name}")
    root = os.path.realpath(skills_root(space_dir, layer, owner_user_id))
    path = os.path.realpath(os.path.join(root, name))
    if path != root and not path.startswith(root + os.sep):
        raise ValueError("技能路径越界")
    return path


def meta_path(space_dir: str, layer: str, owner_user_id: str | None, name: str) -> str:
    return os.path.join(skill_dir(space_dir, layer, owner_user_id, name), "meta.json")


def version_path(space_dir: str, layer: str, owner_user_id: str | None, name: str,
                 version: int) -> str:
    number = int(version)
    if number < 1:
        raise ValueError("版本号必须是正整数")
    return os.path.join(skill_dir(space_dir, layer, owner_user_id, name), "versions",
                        f"v{number}.md")


def ensure_layout(space_dir: str, layer: str, owner_user_id: str | None = None) -> str:
    root = skills_root(space_dir, layer, owner_user_id)
    os.makedirs(root, exist_ok=True)
    return root
