"""接口语言协商与错误文案目录。

语言以 BCP-47 标签表示：``zh-CN``（默认）、``zh-TW``、``en-US``、``hi-IN``、
``es-ES``、``fr-FR``。管理台用 ``?lang=`` 或 ``Accept-Language`` 指定期望语言；
服务端错误消息按语言从目录渲染，未命中时回退英文、再回退中文，最后回退调用方原消息。
"""

from __future__ import annotations

import json
import os
import re
from typing import Any, Mapping


SUPPORTED_LOCALES: tuple[str, ...] = ("zh-CN", "zh-TW", "en-US", "hi-IN", "es-ES", "fr-FR")
DEFAULT_LOCALE = "zh-CN"
FALLBACK_LOCALE = "en-US"

# 语言/地区标签 → 规范 locale。覆盖常见 BCP-47 变体（Hans/Hant/地区码等）。
_ALIASES: dict[str, str] = {
    "zh": "zh-CN", "zh-cn": "zh-CN", "zh-hans": "zh-CN", "zh-sg": "zh-CN",
    "zh-hans-cn": "zh-CN", "zh-hans-sg": "zh-CN",
    "zh-tw": "zh-TW", "zh-hant": "zh-TW", "zh-hk": "zh-TW", "zh-mo": "zh-TW",
    "zh-hant-tw": "zh-TW", "zh-hant-hk": "zh-TW",
    "en": "en-US", "en-us": "en-US", "en-gb": "en-US", "en-au": "en-US",
    "hi": "hi-IN", "hi-in": "hi-IN",
    "es": "es-ES", "es-es": "es-ES", "es-mx": "es-ES", "es-419": "es-ES",
    "fr": "fr-FR", "fr-fr": "fr-FR", "fr-ca": "fr-FR",
}

_MESSAGES_PATH = os.path.join(os.path.dirname(__file__), "i18n_messages.json")


def _load_messages() -> dict[str, dict[str, str]]:
    try:
        with open(_MESSAGES_PATH, "r", encoding="utf-8") as handle:
            raw = json.load(handle)
    except (OSError, ValueError):
        return {}
    result: dict[str, dict[str, str]] = {}
    if isinstance(raw, dict):
        for code, values in raw.items():
            if isinstance(values, dict):
                result[str(code)] = {str(k): str(v) for k, v in values.items() if isinstance(v, str)}
    return result


MESSAGES: dict[str, dict[str, str]] = _load_messages()


def normalize_locale(value: Any) -> str | None:
    """把任意语言标签规范成受支持的 locale；不支持返回 None。"""
    text = str(value or "").strip().lower().replace("_", "-")
    if not text:
        return None
    if text in _ALIASES:
        return _ALIASES[text]
    for known in SUPPORTED_LOCALES:
        if text == known.lower():
            return known
    base = text.split("-")[0]
    return _ALIASES.get(base)


def _accept_language(headers: Mapping[str, str]) -> str:
    raw = ""
    if headers is not None:
        raw = str(headers.get("accept-language") or headers.get("Accept-Language") or "")
    ranked: list[tuple[float, int, str]] = []
    for index, part in enumerate(raw.split(",")):
        piece = part.strip()
        if not piece:
            continue
        tag, _, params = piece.partition(";")
        quality = 1.0
        for param in params.split(";"):
            key, _, val = param.strip().partition("=")
            if key.lower() == "q":
                try:
                    quality = float(val)
                except ValueError:
                    quality = 0.0
        if quality <= 0:
            continue
        ranked.append((quality, index, tag.strip()))
    ranked.sort(key=lambda item: (-item[0], item[1]))
    for _, _, tag in ranked:
        locale = normalize_locale(tag)
        if locale:
            return locale
    return ""


def resolve_locale(headers: Mapping[str, str] | None = None,
                   query: Mapping[str, Any] | None = None) -> str:
    """解析请求语言：显式 ``lang``/``locale`` 参数 > Accept-Language > 默认 zh-CN。"""
    if query:
        for key in ("lang", "locale", "language"):
            value = query.get(key)
            locale = normalize_locale(value)
            if locale:
                return locale
    if headers:
        locale = _accept_language(headers)
        if locale:
            return locale
    return DEFAULT_LOCALE


def translate_error(code: str, locale: str, params: Mapping[str, Any] | None = None) -> str | None:
    """按 locale 渲染错误目录；未命中返回 None（由调用方回退原消息）。"""
    entry = MESSAGES.get(str(code or ""))
    if not entry:
        return None
    text = (entry.get(locale) or entry.get(FALLBACK_LOCALE)
            or entry.get(DEFAULT_LOCALE) or "")
    if not text:
        return None
    if params:
        try:
            text = text.format_map(dict(params))
        except (KeyError, IndexError, ValueError):
            pass
    return text


_QUERY_LANG = re.compile(r"^[A-Za-z]{2,3}(-[A-Za-z0-9]{2,8})*$")


def is_supported_locale(value: Any) -> bool:
    return normalize_locale(value) is not None and bool(_QUERY_LANG.match(str(value or "")))


LANGUAGE_NAMES = {
    "zh-CN": "简体中文",
    "zh-TW": "繁體中文",
    "en-US": "English",
    "hi-IN": "हिन्दी",
    "es-ES": "Español",
    "fr-FR": "Français",
}


def generation_language(language: Any) -> str:
    """把空间设置里的 language 规范成受支持的 locale；auto/未知返回空串。"""
    raw = str(language or "").strip()
    if not raw or raw.lower() == "auto":
        return ""
    return normalize_locale(raw) or ""


def answer_language_rule(language: Any) -> str:
    """拼进对话/Agent 提示词的语言指令。auto 跟随用户提问语言。"""
    locale = generation_language(language)
    if not locale:
        return "回答语言跟随用户提问的语言，先用结论再用依据（引用 uri）。"
    name = LANGUAGE_NAMES.get(locale, locale)
    return f"回答必须使用{name}（{locale}），先用结论再用依据（引用 uri）。"


def content_language_rule(language: Any) -> str:
    """拼进蒸馏/决策/画像合并等后台生成提示词的语言指令。auto 跟随原文。"""
    locale = generation_language(language)
    if not locale:
        return "标题与正文使用与原文相同的语言；原文混合多种语言时以主要语言为准，专有名词保持原样。"
    name = LANGUAGE_NAMES.get(locale, locale)
    return f"标题与正文必须使用{name}（{locale}）书写，专有名词保持原样。"
