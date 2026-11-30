"""ETag on GET responses, and an empty 304 when the client already has them.

The app keeps the catalog (exercise lists, filters, details, foods) on disk and
asks again with `If-None-Match`. When nothing changed - which for the catalog
is nearly always, signed media URLs are reused for 24 h - the answer is a few
hundred bytes of headers instead of the whole JSON again.

The server still runs the query; what is saved is the transfer, which on a
phone connection is the larger cost. Pure ASGI, sits inside GZip so the tag
is computed over the uncompressed body and is the same either way.
"""
from __future__ import annotations

import hashlib

# Bigger bodies are passed through untouched rather than held in memory.
_MAX_BUFFERED = 2 * 1024 * 1024


class ETagMiddleware:
    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] != "GET":
            await self.app(scope, receive, send)
            return

        if_none_match = None
        for name, value in scope.get("headers", []):
            if name == b"if-none-match":
                if_none_match = value.decode("latin-1").strip()
                break

        start: dict | None = None
        chunks: list[bytes] = []
        size = 0
        passthrough = False

        async def capture(message):
            nonlocal start, size, passthrough
            if passthrough:
                await send(message)
                return
            if message["type"] == "http.response.start":
                start = message
                if message["status"] != 200:
                    passthrough = True
                    await send(message)
                return
            if message["type"] != "http.response.body":
                await send(message)
                return

            chunks.append(message.get("body", b""))
            size += len(chunks[-1])
            if size > _MAX_BUFFERED:
                passthrough = True
                await send(start)
                await send({"type": "http.response.body",
                            "body": b"".join(chunks),
                            "more_body": message.get("more_body", False)})
                return
            if message.get("more_body", False):
                return

            body = b"".join(chunks)
            tag = 'W/"' + hashlib.sha1(body).hexdigest()[:20] + '"'
            headers = [
                (k, v) for k, v in start.get("headers", [])
                if k not in (b"etag", b"cache-control")
            ]
            headers.append((b"etag", tag.encode()))
            # Stored, but always revalidated: the client must ask, and the
            # 304 makes asking cheap.
            headers.append((b"cache-control", b"private, no-cache"))

            if if_none_match and tag in [t.strip() for t in if_none_match.split(",")]:
                headers = [(k, v) for k, v in headers
                           if k not in (b"content-length", b"content-type")]
                await send({**start, "status": 304, "headers": headers})
                await send({"type": "http.response.body", "body": b""})
                return

            headers = [(k, v) for k, v in headers if k != b"content-length"]
            headers.append((b"content-length", str(len(body)).encode()))
            await send({**start, "headers": headers})
            await send({"type": "http.response.body", "body": body})

        await self.app(scope, receive, capture)
