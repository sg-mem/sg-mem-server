"""捕获入站脱敏：把常见密钥/凭据替换成占位符，再落盘与蒸馏。

只做「减少泄露面」的尽力而为，不保证覆盖全部格式；脱敏失败放行原文（捕获优先），
但会返回 ``warning`` 让服务日志提示一次。
"""

from __future__ import annotations

import re

# (名称, 正则)：按顺序替换，先长后短。
PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("PRIVATE_KEY", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |PGP )?PRIVATE KEY-----.*?-----END (?:RSA |EC |OPENSSH |PGP )?PRIVATE KEY-----", re.S)),
    ("SK", re.compile(r"(?i)\b(?:sk|rk)-[A-Za-z0-9_-]{12,}\b")),
    ("AWS", re.compile(r"AKIA[0-9A-Z]{16}")),
    ("BEARER", re.compile(r"(?i)authorization\s*[:=]\s*bearer\s+[A-Za-z0-9._~+/=-]{8,}")),
    ("GITHUB", re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}")),
    ("GITEE", re.compile(r"(?i)(gitee|gitlab)[-_]?token\s*[=:]\s*[A-Za-z0-9_-]{8,}")),
    ("ENV_SECRET", re.compile(r"(?i)\b(api[_-]?key|secret|token|password|passwd|pwd)\s*[=:]\s*['\"]?[A-Za-z0-9!@#$%^&*()_+~./=-]{8,}")),
]

WARNING = "捕获脱敏失败：本次放行原文"


def redact(text: str) -> tuple[str, list[str]]:
    """返回 (脱敏后的文本, 命中的类型名)。"""
    redacted = str(text)
    kinds: list[str] = []
    for name, pattern in PATTERNS:
        def replace(match: re.Match[str], name: str = name) -> str:
            if name not in kinds:
                kinds.append(name)
            return f"[REDACTED:{name}]"

        redacted = pattern.sub(replace, redacted)
    return redacted, kinds


def redact_messages(messages: list[dict], max_chars: int = 4000) -> tuple[list[dict], list[str]]:
    """逐条脱敏并截断（保留角色与时间）。"""
    kinds: list[str] = []
    output = []
    for message in messages:
        if not isinstance(message, dict):
            continue
        role = str(message.get("role") or "user")
        content = str(message.get("content") or "")
        safe, hit = redact(content)
        for kind in hit:
            if kind not in kinds:
                kinds.append(kind)
        row = {"role": role, "content": safe[:max_chars]}
        for key in ("time", "id"):
            if message.get(key) is not None:
                row[str(key)] = message[key]
        output.append(row)
    return output, kinds
