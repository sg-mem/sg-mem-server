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


def encode_sse(item: dict[str, Any]) -> str:
    payload = json.dumps(item.get("data") or {}, ensure_ascii=False, default=str)
    return f"event: {item.get('event') or 'message'}\ndata: {payload}\n\n"


def sse_stream(events) -> Any:
    """把 ``{"event","data"}`` 事件流编码成 SSE（text/event-stream）。"""
    for item in events:
        yield encode_sse(item)


_STREAM_END = object()


def _pull(events: Any) -> Any:
    try:
        return next(events)
    except StopIteration:
        return _STREAM_END


async def sse_response(request: Request, events: Any) -> Any:
    """SSE 响应：客户端断开时显式关闭事件生成器。

    Starlette 对同步生成器只会停止拉取，不会调用 ``close()``；
    这里每块后检查断连，并在 finally 里关闭生成器（会话包装器据此写「中断」记录）。
    """
    import asyncio

    from fastapi.responses import StreamingResponse
    from starlette.concurrency import run_in_threadpool

    async def _close_events(wait: Any) -> None:
        """在后台等当前 next() 结束后关闭生成器，确保会话落「中断」记录。"""
        if wait is not None and not wait.done():
            try:
                await asyncio.shield(wait)
            except BaseException:  # noqa: BLE001
                pass
        for _ in range(600):
            try:
                events.close()
                return
            except ValueError:
                await asyncio.sleep(0.05)
            except BaseException:  # noqa: BLE001
                return

    async def body() -> Any:
        pending: Any = None
        try:
            while True:
                pending = asyncio.ensure_future(run_in_threadpool(_pull, events))
                item = await pending
                pending = None
                if item is _STREAM_END:
                    break
                yield encode_sse(item)
                if await request.is_disconnected():
                    break
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - 生成器内部已负责降级/记录，这里只收尾
            pass
        finally:
            # 不能在这里 await（取消时会被再次打断）：交给独立任务收尾。
            asyncio.ensure_future(_close_events(pending))

    return StreamingResponse(body(), media_type="text/event-stream",
                             headers={"cache-control": "no-cache",
                                      "x-accel-buffering": "no"})
