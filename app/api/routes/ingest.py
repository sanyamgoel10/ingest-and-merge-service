from fastapi import APIRouter, Body, Depends, HTTPException

from app.api.dependencies import get_container, require_tenant
from app.container import Container
from app.services.ingestion import InvalidExport

router = APIRouter(prefix="/v1/ingest", tags=["ingest"])


def _ingest(c: Container, tenant: str, kind: str, body: dict) -> dict:
    try:
        return c.ingestion.ingest(tenant, kind, body).to_dict()
    except InvalidExport as e:
        raise HTTPException(422, str(e))


@router.post("/members")
def ingest_members(body: dict = Body(...), tenant: str = Depends(require_tenant),
                   c: Container = Depends(get_container)):
    """Body: one /v1/members export page, as-is."""
    return _ingest(c, tenant, "members", body)


@router.post("/claims")
def ingest_claims(body: dict = Body(...), tenant: str = Depends(require_tenant),
                  c: Container = Depends(get_container)):
    """Body: the /v1/claims/recent export, as-is."""
    return _ingest(c, tenant, "claims", body)
