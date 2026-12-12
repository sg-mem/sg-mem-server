"""5 段 cron 的最小实现：分 时 日 月 周。

支持 ``*``、数字、逗号列表、``a-b`` 范围、``*/n`` / ``a-b/n`` 步进；不支持秒、年、
``L``/``W``/``#`` 等扩展语法。周字段 0 或 7 表示周日。
"""

from __future__ import annotations

import datetime


def _match_field(value: int, field: str, *, low: int, high: int) -> bool:
    field = str(field or "*").strip()
    if field in ("*", "?"):
        return True
    for part in field.split(","):
        part = part.strip()
        if not part:
            continue
        if "/" in part:
            base, step_text = part.split("/", 1)
            try:
                step = int(step_text)
            except ValueError:
                return False
            if step <= 0:
                return False
            if base in ("*", ""):
                start, end = low, high
            elif "-" in base:
                left, right = base.split("-", 1)
                try:
                    start, end = int(left), int(right)
                except ValueError:
                    return False
            else:
                try:
                    start = end = int(base)
                except ValueError:
                    return False
            if start <= value <= end and (value - start) % step == 0:
                return True
            continue
        if "-" in part:
            left, right = part.split("-", 1)
            try:
                if int(left) <= value <= int(right):
                    return True
            except ValueError:
                return False
            continue
        try:
            if value == int(part):
                return True
        except ValueError:
            return False
    return False


def validate(expr: str) -> str:
    """返回空串表示合法，否则返回可读错误。"""
    text = str(expr or "").strip()
    if not text:
        return ""
    fields = text.split()
    if len(fields) != 5:
        return "cron 需要 5 段：分 时 日 月 周（例如 0 3 * * *）"
    minute, hour, day, month, weekday = fields
    checks = [
        (minute, 0, 59, "分"), (hour, 0, 23, "时"),
        (day, 1, 31, "日"), (month, 1, 12, "月"),
        (weekday, 0, 7, "周"),
    ]
    for field, low, high, label in checks:
        for token in field.split(","):
            token = token.strip()
            if not token:
                return f"{label}字段有空的取值"
            base = token.split("/", 1)[0]
            if base in ("*", "?"):
                continue
            if "-" in base:
                left, right = base.split("-", 1)
                try:
                    a, b = int(left), int(right)
                except ValueError:
                    return f"{label}字段取值非法：{token}"
                if a < low or b > high or a > b:
                    return f"{label}字段超出 {low}-{high}：{token}"
            else:
                try:
                    value = int(base)
                except ValueError:
                    return f"{label}字段取值非法：{token}"
                if value < low or value > high:
                    return f"{label}字段超出 {low}-{high}：{token}"
            if "/" in token:
                try:
                    if int(token.split("/", 1)[1]) <= 0:
                        return f"{label}字段步进必须大于 0：{token}"
                except ValueError:
                    return f"{label}字段步进非法：{token}"
    return ""


def matches(expr: str, moment: datetime.datetime | None = None) -> bool:
    moment = moment or datetime.datetime.now().astimezone()
    fields = str(expr or "").split()
    if len(fields) != 5 or validate(expr):
        return False
    minute, hour, day, month, weekday = fields
    cron_weekday = (moment.weekday() + 1) % 7
    return (_match_field(moment.minute, minute, low=0, high=59)
            and _match_field(moment.hour, hour, low=0, high=23)
            and _match_field(moment.day, day, low=1, high=31)
            and _match_field(moment.month, month, low=1, high=12)
            and _match_field(cron_weekday, weekday, low=0, high=7))
