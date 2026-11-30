"""Enforce byte limits as ASGI receives request bodies, including chunked uploads."""

from threading import BoundedSemaphore

from fastapi import HTTPException
from starlette.datastructures import Headers
from starlette.formparsers import MultiPartException
from starlette.responses import JSONResponse

from app.config import settings


JSON_BODY_LIMIT = 8 * 1024 * 1024


class RequestBodyLimit:
    def __init__(self, app):
        self.app = app
        self.uploads = BoundedSemaphore(2)

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] not in {"POST", "PUT", "PATCH", "DELETE"}:
            return await self.app(scope, receive, send)

        # JSON may carry a million Unicode characters. Multipart needs room for
        # the advertised batch size plus filenames, boundaries and form fields.
        upload = scope["path"].rstrip("/") == "/api/materials/upload"
        limit = (settings.max_upload_batch_mb + 1) * 1024 * 1024 if upload else JSON_BODY_LIMIT
        headers = Headers(scope=scope)
        oversized = JSONResponse({"error": {"code": "REQUEST_TOO_LARGE", "message": "请求内容过大，请分批提交"}}, 413)
        declared = headers.get("content-length", "")
        if declared and (not declared.isascii() or not declared.isdecimal() or len(declared) > 19 or int(declared) > limit):
            return await oversized(scope, receive, send)

        received = 0
        exceeded = False

        async def limited_receive():
            nonlocal received, exceeded
            message = await receive()
            received += len(message.get("body", b""))
            if received > limit:
                exceeded = True
                if headers.get("content-type", "").lower().startswith("multipart/"):
                    # The multipart parser closes partially spooled files on this exception.
                    raise MultiPartException("Request body too large")
                raise HTTPException(413)
            return message

        async def limited_send(message):
            if not exceeded:
                await send(message)
            elif message["type"] == "http.response.start":
                await oversized(scope, receive, send)

        if upload and not self.uploads.acquire(blocking=False):
            busy = JSONResponse({"error": {"code": "UPLOAD_BUSY", "message": "上传处理中，请稍后重试"}},
                                429, headers={"Retry-After": "5"})
            return await busy(scope, receive, send)
        try:
            await self.app(scope, limited_receive, limited_send)
        finally:
            if upload:
                self.uploads.release()
