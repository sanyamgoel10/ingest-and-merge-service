from fastapi import APIRouter, Depends
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse

from app.api.dependencies import get_container
from app.container import Container

router = APIRouter(tags=["ops"])

_STARTING_PAGE = """<!doctype html><html><head><title>Starting up</title>
<meta http-equiv="refresh" content="5">
<style>body{font-family:system-ui;margin:3rem;max-width:560px;color:#333}</style></head>
<body><h1>Service is starting up</h1><p>Status: %s. This page checks again every
5 seconds and opens the API docs once the service is ready.</p></body></html>"""


def check_readiness(c: Container) -> dict:
    """DB reachable and, if seeding is on, data loaded."""
    if not c.db.ping():
        return {"ready": False, "db": "unavailable"}
    total = c.status.golden_total()
    if c.settings.seed_on_startup and not total:
        return {"ready": False, "db": "ok", "reason": "no data loaded"}
    return {"ready": True, "db": "ok", "golden_members": total}


@router.get("/", include_in_schema=False)
def root(c: Container = Depends(get_container)):
    """Opening the bare URL runs the readiness check: ready -> API docs;
    otherwise a page that re-checks every 5 seconds until it is."""
    status = check_readiness(c)
    if status["ready"]:
        return RedirectResponse("/docs")
    detail = status.get("reason") or f"database {status['db']}"
    return HTMLResponse(_STARTING_PAGE % detail, status_code=503)


@router.get("/health")
def health():
    """Liveness: the process is up."""
    return {"status": "ok"}


@router.get("/ready")
def ready(c: Container = Depends(get_container)):
    status = check_readiness(c)
    return status if status["ready"] else JSONResponse(status, status_code=503)


@router.get("/metrics", response_class=PlainTextResponse)
def metrics(c: Container = Depends(get_container)):
    lines = [f"app_{k} {v}" for k, v in c.metrics.snapshot().items()]
    for tenant, s in c.status.all_tenants().items():
        for k in ("source_records", "golden_members", "quarantined", "review_queue",
                  "suppressed_members"):
            lines.append(f'app_{k}{{tenant="{tenant}"}} {s[k]}')
    return "\n".join(lines) + "\n"
