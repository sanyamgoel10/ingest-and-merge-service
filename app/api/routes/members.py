"""Read API for downstream agents. Every call is tenant-scoped by API key.

Member identifiers and names are only ever sent in POST bodies, so they stay
out of URLs and access logs. golden_id is an opaque hash and is URL-safe.
"""
from fastapi import APIRouter, Depends, HTTPException, Query

from app.api.dependencies import get_container, require_tenant
from app.api.schemas import LookupRequest, ResolveRequest, SearchRequest
from app.container import Container
from app.services.queries import SearchFilters
from app.services.review import ReviewNotFound

router = APIRouter(prefix="/v1", tags=["members"])


def _found(view: dict | None) -> dict:
    if view is None:
        raise HTTPException(404, "member not found")
    return view


@router.post("/members/lookup")
def lookup(q: LookupRequest, tenant: str = Depends(require_tenant),
           c: Container = Depends(get_container)):
    return _found(c.queries.lookup(tenant, member_id=q.member_id, golden_id=q.golden_id))


@router.get("/members/{golden_id}")
def get_member(golden_id: str, tenant: str = Depends(require_tenant),
               c: Container = Depends(get_container)):
    return _found(c.queries.lookup(tenant, golden_id=golden_id))


@router.post("/members/search")
def search(q: SearchRequest, tenant: str = Depends(require_tenant),
           c: Container = Depends(get_container)):
    """Never returns do-not-contact or deceased members."""
    return c.queries.search(tenant, SearchFilters(**q.model_dump()))


@router.get("/care-managers")
def care_managers(tenant: str = Depends(require_tenant), c: Container = Depends(get_container)):
    return {"care_managers": c.queries.care_managers(tenant)}


@router.get("/worklist")
def worklist(care_manager: str = Query(..., description="Staff name, e.g. 'Dube N.'"),
             limit: int = Query(25, ge=1, le=200),
             tenant: str = Depends(require_tenant), c: Container = Depends(get_container)):
    """Prioritised outreach list for one care manager. Excludes do-not-contact,
    deceased and no-gap members. Care manager names are staff data, not member
    data, so they are allowed in the query string."""
    items = c.queries.worklist(tenant, care_manager, limit)
    return {"care_manager": care_manager, "as_of": c.settings.as_of.isoformat(),
            "count": len(items), "items": items}


@router.get("/review-queue")
def review_queue(tenant: str = Depends(require_tenant), c: Container = Depends(get_container)):
    """Pending identity decisions. Opaque ids only; `holding_from_outreach` lists
    golden records held until the item is resolved (held, never silently dropped)."""
    return {"items": c.review.pending(tenant)}


@router.post("/review-queue/{review_id}/resolve")
def resolve_review(review_id: str, body: ResolveRequest, tenant: str = Depends(require_tenant),
                   c: Container = Depends(get_container)):
    """same_person: merge the pair (strictest consent applies).
    different_people: keep apart and lift any identity hold. Rebuilds immediately."""
    try:
        return c.review.resolve(tenant, review_id, body.decision)
    except ReviewNotFound:
        raise HTTPException(404, "review item not found")
