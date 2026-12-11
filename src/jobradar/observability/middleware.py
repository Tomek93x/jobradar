"""ASGI middleware: request id, access log and request duration metric."""

import logging
import re
import time
import uuid

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from jobradar.observability.logs import request_id_var
from jobradar.observability.metrics import HTTP_REQUEST_DURATION

logger = logging.getLogger("jobradar.access")

REQUEST_ID_HEADER = "x-request-id"
# A client-supplied id is reused only when it is short and harmless (log injection).
_SAFE_ID = re.compile(r"^[A-Za-z0-9._-]{1,64}$")


class RequestContextMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        incoming = dict(scope["headers"]).get(REQUEST_ID_HEADER.encode(), b"").decode("latin-1")
        request_id = incoming if _SAFE_ID.match(incoming) else uuid.uuid4().hex
        token = request_id_var.set(request_id)
        status = 500
        started = time.perf_counter()

        async def send_with_id(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                message.setdefault("headers", [])
                message["headers"].append((REQUEST_ID_HEADER.encode(), request_id.encode()))
            await send(message)

        try:
            await self.app(scope, receive, send_with_id)
        finally:
            duration = time.perf_counter() - started
            route = scope.get("route")
            # Route templates keep the label set small; unknown paths share one label.
            template = getattr(route, "path_format", None) or getattr(route, "path", None)
            label = template or "unmatched"
            HTTP_REQUEST_DURATION.labels(scope["method"], label, str(status)).observe(duration)
            if label != "/metrics":
                # Behind Traefik uvicorn (--proxy-headers) has already put the visitor's
                # address from X-Forwarded-For here: the same one the per-IP limits use.
                client = scope.get("client")
                client_ip = client[0] if client else None
                logger.info(
                    "%s %s %s %.1f ms",
                    scope["method"],
                    scope["path"],
                    status,
                    duration * 1000,
                    extra={"method": scope["method"], "path": scope["path"], "route": label,
                           "status": status, "duration_ms": round(duration * 1000, 1),
                           "client_ip": client_ip},
                )  # fmt: skip
            request_id_var.reset(token)
