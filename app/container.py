"""Composition root: the only place concrete classes are wired together (DIP).
Swap the matcher, weights or store here without touching the code that uses them."""
from dataclasses import dataclass

from app.core.config import Settings
from app.core.metrics import RequestMetrics
from app.domain.matching import DemographicMatcher
from app.domain.merge import MergeEngine
from app.domain.priority import PriorityScorer
from app.domain.survivorship import SurvivorshipPolicy
from app.domain.validation import ClaimValidator, MemberValidator
from app.domain.validation_v2 import MemberV2Validator, VersionedMemberValidator
from app.persistence.database import Database
from app.persistence.unit_of_work import UnitOfWorkFactory
from app.services.ingestion import ClaimFeedHandler, IngestionService, MemberFeedHandler
from app.services.queries import MemberQueryService
from app.services.rebuild import GoldenRebuildService
from app.services.review import ReviewService
from app.services.seeding import Seeder
from app.services.status import StatusService


@dataclass
class Container:
    settings: Settings
    db: Database
    ingestion: IngestionService
    queries: MemberQueryService
    status: StatusService
    review: ReviewService
    seeder: Seeder
    metrics: RequestMetrics


def build_container(settings: Settings) -> Container:
    db = Database(settings.database_url)
    db.create_schema()
    uow_factory = UnitOfWorkFactory(db)

    rebuilder = GoldenRebuildService(
        MergeEngine(DemographicMatcher(), SurvivorshipPolicy()),
        PriorityScorer(settings.as_of),
        enabled_schema_versions=frozenset({1, 2} if settings.member_v2_enabled else {1}),
    )
    v1 = MemberValidator(max_birth_year=settings.as_of.year)
    member_validator = VersionedMemberValidator(v1, MemberV2Validator(v1),
                                                v2_enabled=settings.member_v2_enabled)
    ingestion = IngestionService(uow_factory, [
        MemberFeedHandler(member_validator),
        ClaimFeedHandler(ClaimValidator()),
    ], rebuilder)

    return Container(
        settings=settings,
        db=db,
        ingestion=ingestion,
        queries=MemberQueryService(uow_factory),
        status=StatusService(db, uow_factory),
        review=ReviewService(uow_factory, rebuilder),
        seeder=Seeder(ingestion),
        metrics=RequestMetrics(),
    )
