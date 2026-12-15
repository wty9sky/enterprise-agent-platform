"""SSE 事件传输层。

事件由后台任务写入队列，HTTP 层因此在模型思考期间还能发送 keep-alive
注释。取消响应（客户关掉标签页）会一并取消生产者，harness 得以先把挂起
状态落盘，而不是泄漏一个后台任务。
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from typing import Any

from fastapi.responses import StreamingResponse

HEARTBEAT_SECONDS = 12.0


def sse_response(events: AsyncIterator[dict[str, Any]]) -> StreamingResponse:
    async def body() -> AsyncIterator[str]:
        queue: asyncio.Queue[tuple[str, Any]] = asyncio.Queue()

        async def produce() -> None:
            try:
                async for item in events:
                    await queue.put(("event", item))
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # pragma: no cover - defensive
                await queue.put(("error", exc))
            finally:
                await queue.put(("done", None))

        producer = asyncio.create_task(produce())
        try:
            while True:
                try:
                    kind, payload = await asyncio.wait_for(queue.get(), timeout=HEARTBEAT_SECONDS)
                except TimeoutError:
                    yield ": ping\n\n"
                    continue
                if kind == "done":
                    break
                if kind == "error":
                    yield f"data: {json.dumps({'type': 'error', 'kind': 'stream_error', 'message': str(payload)}, ensure_ascii=False)}\n\n"
                    continue
                yield f"data: {json.dumps(payload, ensure_ascii=False, default=str)}\n\n"
            yield f"data: {json.dumps({'type': 'stream.end'}, ensure_ascii=False)}\n\n"
        finally:
            if not producer.done():
                producer.cancel()
            try:
                await producer
            except (asyncio.CancelledError, Exception):
                pass

    return StreamingResponse(
        body(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )