import logging
import time
import uuid

from fastapi import FastAPI, Request

log = logging.getLogger("api")


def install_access_log(app: FastAPI) -> None:
    """One structured line per request: route template, never the raw path or
    query string, so member identifiers can't reach the logs via URLs."""

    @app.middleware("http")
    async def access_log(request: Request, call_next):
        request_id = request.headers.get("x-request-id") or uuid.uuid4().hex[:12]
        started = time.perf_counter()
        status = 500
        try:
            response = await call_next(request)
            status = response.status_code
            response.headers["x-request-id"] = request_id
            return response
        finally:
            request.app.state.container.metrics.record(status)
            route = request.scope.get("route")
            log.info("request", extra={
                "request_id": request_id, "method": request.method,
                "route": getattr(route, "path", "unmatched"), "status": status,
                "duration_ms": round((time.perf_counter() - started) * 1000, 1)})
