"""Unit of Work: one transaction, one tenant, all repositories bound to both.

An ingest (insert batch + records + rebuild golden records) commits or rolls
back as a whole, so a crash mid-way never leaves a half-merged state.
"""
import threading
from collections import defaultdict
from contextlib import contextmanager
from typing import Iterator

from app.persistence.database import Database
from app.persistence.repositories import (AuditRepository, BatchRepository, ClaimRepository,
                                          GoldenRepository, LinkRepository,
                                          QuarantineRepository, ReviewRepository,
                                          ReviewResolutionRepository,
                                          SourceRecordRepository, TenantStateRepository)


class UnitOfWork:
    def __init__(self, conn, tenant: str) -> None:
        self.tenant = tenant
        self.batches = BatchRepository(conn, tenant)
        self.sources = SourceRecordRepository(conn, tenant)
        self.quarantine = QuarantineRepository(conn, tenant)
        self.claims = ClaimRepository(conn, tenant)
        self.goldens = GoldenRepository(conn, tenant)
        self.links = LinkRepository(conn, tenant)
        self.reviews = ReviewRepository(conn, tenant)
        self.resolutions = ReviewResolutionRepository(conn, tenant)
        self.audit = AuditRepository(conn, tenant)
        self.state = TenantStateRepository(conn, tenant)


class UnitOfWorkFactory:
    def __init__(self, db: Database) -> None:
        self.db = db
        self._locks: dict[str, threading.Lock] = defaultdict(threading.Lock)
        self._guard = threading.Lock()

    def _process_lock(self, tenant: str) -> threading.Lock:
        with self._guard:
            return self._locks[tenant]

    @contextmanager
    def write(self, tenant: str) -> Iterator[UnitOfWork]:
        """Serialized per tenant: in-process lock + Postgres advisory lock."""
        with self._process_lock(tenant), self.db.engine.begin() as conn:
            self.db.lock_tenant(conn, tenant)
            yield UnitOfWork(conn, tenant)

    @contextmanager
    def read(self, tenant: str) -> Iterator[UnitOfWork]:
        with self.db.engine.connect() as conn:
            yield UnitOfWork(conn, tenant)
