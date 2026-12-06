"""Correlation-id middleware: every request gets an id that flows into logs and audit events."""

import re
import uuid

from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import Response

_SAFE_ID = re.compile(r"^[A-Za-z0-9._-]{8,64}$")


class CorrelationIdMiddleware(BaseHTTPMiddleware):
    header = "X-Correlation-Id"

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        incoming = request.headers.get(self.header, "")
        cid = incoming if _SAFE_ID.match(incoming) else uuid.uuid4().hex
        request.state.correlation_id = cid
        response = await call_next(request)
        response.headers[self.header] = cid
        return response
