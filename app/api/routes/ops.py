from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse, PlainTextResponse, RedirectResponse

from app.api.dependencies import get_container
from app.container import Container

router = APIRouter(tags=["ops"])


@router.get("/", include_in_schema=False)
def root():
    """Send people opening the bare URL to the interactive API docs."""
    return RedirectResponse("/docs")


@router.get("/health")
def health():
    """Liveness: the process is up."""
    return {"status": "ok"}


@router.get("/ready")
def ready(c: Container = Depends(get_container)):
    """Readiness: DB reachable and, if seeding is on, data loaded."""
    if not c.db.ping():
        return JSONResponse({"ready": False, "db": "unavailable"}, status_code=503)
    total = c.status.golden_total()
    if c.settings.seed_on_startup and not total:
        return JSONResponse({"ready": False, "db": "ok", "reason": "no data loaded"}, status_code=503)
    return {"ready": True, "db": "ok", "golden_members": total}


@router.get("/metrics", response_class=PlainTextResponse)
def metrics(c: Container = Depends(get_container)):
    lines = [f"app_{k} {v}" for k, v in c.metrics.snapshot().items()]
    for tenant, s in c.status.all_tenants().items():
        for k in ("source_records", "golden_members", "quarantined", "review_queue",
                  "suppressed_members"):
            lines.append(f'app_{k}{{tenant="{tenant}"}} {s[k]}')
    return "\n".join(lines) + "\n"
