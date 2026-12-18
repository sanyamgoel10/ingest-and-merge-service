"""Identity review queue: list and resolve possible duplicates / reused ids.

Items are addressed by an opaque review_id (a hash), and expose only opaque
golden ids, so no member identifier or name ever reaches a URL or a log.
"""
import hashlib
import logging

from app.domain.models import ReviewDecision, ReviewItem
from app.persistence.unit_of_work import UnitOfWorkFactory
from app.services.rebuild import GoldenRebuildService

log = logging.getLogger("review")


def review_id(tenant: str, item: ReviewItem) -> str:
    a, b = sorted((item.member_a, item.member_b))
    return "rv_" + hashlib.sha256(f"{tenant}|{a}|{b}".encode()).hexdigest()[:16]


class ReviewNotFound(LookupError):
    pass


class ReviewService:
    def __init__(self, uow_factory: UnitOfWorkFactory, rebuilder: GoldenRebuildService) -> None:
        self.uow_factory = uow_factory
        self.rebuilder = rebuilder

    def pending(self, tenant: str) -> list[dict]:
        with self.uow_factory.read(tenant) as uow:
            links = uow.links.as_map()
            goldens = {g["golden_id"]: g for g in uow.goldens.all()}
            items = uow.reviews.all()
        out = []
        for r in items:
            ga, gb = links.get(r.member_a), links.get(r.member_b)
            held = [g for g in (ga, gb)
                    if "identity_conflict_hold" in goldens.get(g, {}).get("suppression_reasons", [])]
            out.append({"review_id": review_id(tenant, r), "reason": r.reason,
                        "golden_a": ga, "golden_b": gb, "holding_from_outreach": held})
        return out

    def resolve(self, tenant: str, rid: str, decision: ReviewDecision) -> dict:
        with self.uow_factory.write(tenant) as uow:
            item = next((r for r in uow.reviews.all() if review_id(tenant, r) == rid), None)
            if item is None:
                raise ReviewNotFound(rid)
            uow.resolutions.save(item.member_a, item.member_b, decision.value)
            goldens = self.rebuilder.rebuild(uow)
            uow.state.touch(rebuilt=True)
        log.info("review_resolved", extra={"tenant": tenant, "review_id": rid,
                                           "decision": decision.value, "goldens": goldens})
        return {"review_id": rid, "decision": decision.value, "golden_members": goldens}
