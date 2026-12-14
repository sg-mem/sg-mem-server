"""HTTP 层公共工具：请求体解析与响应包装。"""

from __future__ import annotations

import json
from typing import Any

from fastapi import Request
from fastapi.responses import JSONResponse

from server.core.errors import invalid_argument


MAX_BODY = 1024 * 1024


async def json_body(request: Request, *, allow_empty: bool = False) -> dict[str, Any]:
    raw = await request.body()
    if not raw:
        if allow_empty:
            return {}
        raise invalid_argument("请求体必须是 JSON 对象（≤1 MiB）")
    if len(raw) > MAX_BODY:
        raise invalid_argument("请求体超过 1 MiB 上限")
    try:
        parsed = json.loads(raw.decode("utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise invalid_argument("请求体必须是合法 JSON")
    if not isinstance(parsed, dict):
        raise invalid_argument("请求体必须是 JSON 对象")
    return parsed


def result_response(payload: dict[str, Any]) -> JSONResponse:
    status = 200 if payload.get("ok") is not False else 400
    return JSONResponse(payload, status_code=status)
