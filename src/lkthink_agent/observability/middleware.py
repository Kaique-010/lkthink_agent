from __future__ import annotations

import uuid
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

from lkthink_agent.observability.context import ExecutionContext, reset_context, set_context


class ObservabilityContextMiddleware(BaseHTTPMiddleware):
    """Propaga X-Request-ID, X-Tenant-ID e X-User-ID automaticamente via ContextVar."""

    async def dispatch(self, request: Request, call_next) -> Response:
        request_id = request.headers.get("X-Request-ID", str(uuid.uuid4()))
        tenant_id = request.headers.get("X-Tenant-ID", "default")
        user_id = request.headers.get("X-User-ID", "anonymous")

        token = set_context(
            ExecutionContext(
                request_id=request_id,
                tenant_id=tenant_id,
                user_id=user_id,
            )
        )
        try:
            response = await call_next(request)
            response.headers["X-Request-ID"] = request_id
            return response
        finally:
            reset_context(token)