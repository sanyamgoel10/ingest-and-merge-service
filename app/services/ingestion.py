"""Ingestion. Idempotency comes from three layers:

1. Batch content hash: an identical page replayed is a no-op (nothing written).
2. Record content hash: a record already stored (nightly full dump, overlapping
   page) is skipped; UNIQUE(tenant, content_hash) enforces it in the database.
3. Golden records are a pure function of the stored set and are rebuilt in the
   same transaction, so order and replays can't change results.

Each feed type is a FeedHandler (Strategy). Adding a feed means adding a
handler, not editing IngestionService (OCP). Quarantine handling lives once,
in the base class (Template Method).
"""
import logging
from abc import ABC, abstractmethod
from dataclasses import asdict, dataclass

from app.domain.hashing import content_hash
from app.domain.models import MemberRecord, SourceVersion, ValidationResult
from app.domain.validation import ClaimValidator, Validator
from app.persistence.unit_of_work import UnitOfWork, UnitOfWorkFactory
from app.services.rebuild import GoldenRebuildService

log = logging.getLogger("ingest")


class InvalidExport(ValueError):
    pass


class UnknownFeed(ValueError):
    pass


@dataclass(frozen=True)
class IngestResult:
    status: str
    batch_id: int
    records: int = 0
    new: int = 0
    duplicates: int = 0
    quarantined: int = 0

    def to_dict(self) -> dict:
        return asdict(self)


class FeedHandler(ABC):
    kind: str

    @abstractmethod
    def validate(self, raw) -> ValidationResult: ...

    @abstractmethod
    def store(self, uow: UnitOfWork, result: ValidationResult, raw_hash: str,
              snapshot_date: str | None, batch_id: int) -> bool:
        """Persist a valid record. Return False if it was already stored."""

    def handle(self, uow, raw, snapshot_date, batch_id) -> str:
        raw_hash = content_hash(raw)
        result = self.validate(raw)
        if not result.ok:
            uow.quarantine.add(self.kind, raw_hash, result.reasons, raw, batch_id)
            return "quarantined"
        return "new" if self.store(uow, result, raw_hash, snapshot_date, batch_id) else "duplicate"


class MemberFeedHandler(FeedHandler):
    kind = "members"

    def __init__(self, validator: Validator[MemberRecord]) -> None:
        self.validator = validator  # v1-only or VersionedMemberValidator (v1 + v2)

    def validate(self, raw):
        return self.validator.validate(raw)

    def store(self, uow, result, raw_hash, snapshot_date, batch_id):
        version = SourceVersion(result.value, snapshot_date, raw_hash, result.flags)
        return uow.sources.add(version, batch_id)


class ClaimFeedHandler(FeedHandler):
    kind = "claims"

    def __init__(self, validator: ClaimValidator) -> None:
        self.validator = validator

    def validate(self, raw):
        return self.validator.validate(raw)

    def store(self, uow, result, raw_hash, snapshot_date, batch_id):
        return uow.claims.add(result.value, raw_hash)


class IngestionService:
    def __init__(self, uow_factory: UnitOfWorkFactory, handlers: list[FeedHandler],
                 rebuilder: GoldenRebuildService) -> None:
        self.uow_factory = uow_factory
        self.handlers = {h.kind: h for h in handlers}
        self.rebuilder = rebuilder

    def ingest(self, tenant: str, kind: str, body: dict) -> IngestResult:
        handler = self.handlers.get(kind)
        if handler is None:
            raise UnknownFeed(f"unknown feed '{kind}'")
        records = self._records(body)

        batch_hash = content_hash(body)
        with self.uow_factory.write(tenant) as uow:
            existing = uow.batches.find(kind, batch_hash)
            if existing is not None:
                log.info("batch_replayed", extra={"tenant": tenant, "kind": kind,
                                                  "batch_id": existing})
                return IngestResult("duplicate_batch", existing)

            batch_id = uow.batches.create(kind, batch_hash, len(records))
            counts = {"new": 0, "duplicate": 0, "quarantined": 0}
            for raw in records:
                counts[handler.handle(uow, raw, body.get("snapshot_date"), batch_id)] += 1
            uow.batches.finalize(batch_id, counts["new"], counts["duplicate"], counts["quarantined"])

            if counts["new"]:
                self.rebuilder.rebuild(uow)
            uow.state.touch(rebuilt=bool(counts["new"]))

        result = IngestResult("ingested", batch_id, len(records), counts["new"],
                              counts["duplicate"], counts["quarantined"])
        log.info("batch_ingested", extra={"tenant": tenant, "kind": kind, "batch_id": batch_id,
                                          "records": result.records, "new": result.new,
                                          "duplicates": result.duplicates,
                                          "quarantined": result.quarantined})
        return result

    @staticmethod
    def _records(body) -> list:
        """v1 pages carry rows in 'data'; v2 deliveries in 'records'."""
        if isinstance(body, dict):
            for key in ("data", "records"):
                if isinstance(body.get(key), list):
                    return body[key]
        raise InvalidExport("body must be an export object with a 'data' or 'records' list")

    def rebuild_all(self, tenants: list[str]) -> None:
        """Recompute golden records, e.g. at startup after a flag change."""
        for tenant in tenants:
            with self.uow_factory.write(tenant) as uow:
                self.rebuilder.rebuild(uow)
                uow.state.touch(rebuilt=True)
