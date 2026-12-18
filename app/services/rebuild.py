from app.domain.merge import MergeEngine
from app.domain.models import ClaimRecord
from app.domain.priority import PriorityScorer
from app.persistence.unit_of_work import UnitOfWork


class GoldenRebuildService:
    """Recomputes a tenant's golden records from its full source set.

    Full recompute keeps the result a pure function of stored data (order- and
    replay-independent). Fine at this size; the architecture note covers the
    incremental, per-block version needed at 5M records.
    """

    def __init__(self, engine: MergeEngine, scorer: PriorityScorer) -> None:
        self.engine = engine
        self.scorer = scorer

    def rebuild(self, uow: UnitOfWork) -> int:
        result = self.engine.merge(uow.tenant, uow.sources.all())

        claims_by_golden: dict[str, list[ClaimRecord]] = {}
        for claim in uow.claims.all():
            gid = result.links.get(claim.member_id)
            if gid:
                claims_by_golden.setdefault(gid, []).append(claim)

        for golden in result.goldens:
            golden.recent_claims = sorted(claims_by_golden.get(golden.golden_id, []),
                                          key=lambda c: (c.service_date, c.code))
            golden.priority = self.scorer.score(golden, golden.recent_claims)

        uow.goldens.replace_all(result.goldens)
        uow.links.replace_all(result.links)
        uow.reviews.replace_all(result.reviews)
        uow.audit.replace_all(result.audit)
        return len(result.goldens)
