"""`Server-Timing` on every response: time in the handler, time in SQL, statements.

The app's performance screen reads this header to split a request's latency
into network, server and database. Without it a slow request cannot say
whether the phone, the region or the query is to blame.

Pure ASGI, not `BaseHTTPMiddleware`: the header is added when the response
starts, and nothing about the body is buffered. The per-request counter is a
mutable object in a ContextVar; sync endpoints run in a worker thread with a
*copy* of the context, so they mutate the same object the middleware reads.
"""
from __future__ import annotations

import time
from contextvars import ContextVar

from sqlalchemy import event
from sqlalchemy.engine import Engine


class _Counter:
    __slots__ = ("statements", "db_seconds", "extra")

    def __init__(self) -> None:
        self.statements = 0
        self.db_seconds = 0.0
        self.extra: list[str] = []


_current: ContextVar[_Counter | None] = ContextVar("server_timing", default=None)


def install_sql_listeners(engine: Engine) -> None:
    @event.listens_for(engine, "before_cursor_execute")
    def _before(conn, cursor, statement, parameters, context, executemany):
        conn.info.setdefault("_st_start", []).append(time.perf_counter())

    @event.listens_for(engine, "after_cursor_execute")
    def _after(conn, cursor, statement, parameters, context, executemany):
        stack = conn.info.get("_st_start")
        started = stack.pop() if stack else None
        counter = _current.get()
        if counter is None or started is None:
            return
        counter.statements += 1
        counter.db_seconds += time.perf_counter() - started


def add(*metrics: str) -> None:
    """Extra `Server-Timing` entries for this request (e.g. the AI's rounds).

    Only reaches the header if added before the response starts, so a
    streamed answer's figures go to the log instead."""
    counter = _current.get()
    if counter is not None:
        counter.extra.extend(metrics)


class ServerTimingMiddleware:
    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        counter = _Counter()
        token = _current.set(counter)
        started = time.perf_counter()

        async def send_with_timing(message):
            if message["type"] == "http.response.start":
                total_ms = (time.perf_counter() - started) * 1000
                db_ms = counter.db_seconds * 1000
                value = (
                    f'app;dur={total_ms:.1f}, '
                    f'db;dur={db_ms:.1f};desc="{counter.statements}"'
                )
                if counter.extra:
                    value = ", ".join([value, *counter.extra])
                headers = list(message.get("headers", []))
                headers.append((b"server-timing", value.encode()))
                message = {**message, "headers": headers}
            await send(message)

        try:
            await self.app(scope, receive, send_with_timing)
        finally:
            _current.reset(token)
