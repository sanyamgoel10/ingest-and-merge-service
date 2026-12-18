from app.persistence.database import Database
from app.persistence.unit_of_work import UnitOfWorkFactory


class StatusService:
    """Counts and timestamps only. No member-level data ever leaves here."""

    def __init__(self, db: Database, uow_factory: UnitOfWorkFactory) -> None:
        self.db = db
        self.uow_factory = uow_factory

    def tenant_status(self, tenant: str) -> dict:
        with self.uow_factory.read(tenant) as uow:
            g = uow.goldens.table.c
            return {
                "batches": uow.batches.count(),
                "source_records": uow.sources.count(),
                "golden_members": uow.goldens.count(),
                "merged_clusters": uow.audit.count(),
                "suppressed_members": uow.goldens.count(g.suppressed.is_(True)),
                "worklist_eligible": uow.goldens.count(g.score.is_not(None)),
                "review_queue": uow.reviews.count(),
                "held_for_identity_review": sum(
                    "identity_conflict_hold" in g["suppression_reasons"] for g in uow.goldens.all()),
                "review_decisions": uow.resolutions.count(),
                "quarantined": uow.quarantine.count(),
                "quarantine_reasons": uow.quarantine.reason_counts(),
                "claims": uow.claims.count(),
                **uow.state.get(),
            }

    def all_tenants(self) -> dict[str, dict]:
        return {t: self.tenant_status(t) for t in self.db.tenants()}

    def golden_total(self) -> int:
        return sum(s["golden_members"] for s in self.all_tenants().values())
