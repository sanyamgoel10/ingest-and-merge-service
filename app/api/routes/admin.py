import html

from fastapi import APIRouter, Depends
from fastapi.responses import HTMLResponse

from app.api.dependencies import get_container, require_admin
from app.container import Container

router = APIRouter(tags=["admin"], dependencies=[Depends(require_admin)])


@router.get("/v1/admin/status")
def admin_status(c: Container = Depends(get_container)):
    return c.status.all_tenants()


@router.get("/admin", response_class=HTMLResponse)
def admin_view(c: Container = Depends(get_container)):
    """Minimal status page: counts and last ingest only, no member data."""
    sections = ""
    for tenant, stats in c.status.all_tenants().items():
        rows = "".join(f"<tr><td>{html.escape(k)}</td><td>{html.escape(str(v))}</td></tr>"
                       for k, v in stats.items())
        sections += f"<h2>Tenant: {html.escape(tenant)}</h2><table>{rows}</table>"
    return f"""<!doctype html><html><head><title>Ingest status</title>
<style>body{{font-family:system-ui;margin:2rem;max-width:760px}}
table{{border-collapse:collapse;width:100%}}
td{{border-bottom:1px solid #ddd;padding:.35rem .5rem}}td:first-child{{color:#555;width:45%}}</style>
</head><body><h1>Sunfield ingest-and-merge: status</h1>
<p>As-of date {c.settings.as_of.isoformat()}. Counts only, no member data.</p>
{sections or '<p>No data ingested.</p>'}</body></html>"""
