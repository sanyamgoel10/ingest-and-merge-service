"""Tenant-scoped repositories.

Each repository is constructed with one tenant and adds `tenant = :tenant` to
every statement itself, so no caller can forget the filter. Tenant isolation is
a property of the data-access layer, not a convention each query must follow.
"""
from datetime import datetime, timezone

from sqlalchemy import Table, delete, func, insert, select
from sqlalchemy.engine import Connection

from app.domain.models import (ClaimRecord, GoldenMember, MemberRecord, MergeAuditEntry,
                               ReviewItem, SourceVersion)
from app.persistence import tables as t


def _now() -> datetime:
    return datetime.now(timezone.utc)


class TenantRepository:
    table: Table

    def __init__(self, conn: Connection, tenant: str) -> None:
        self.conn = conn
        self.tenant = tenant

    def _where(self, *conds):
        return (self.table.c.tenant == self.tenant, *conds)

    def count(self, *conds) -> int:
        return self.conn.execute(
            select(func.count()).select_from(self.table).where(*self._where(*conds))).scalar()

    def _insert_if_absent(self, row: dict, *key_cols: str) -> bool:
        """Insert unless a row with the same tenant+key exists. The table's UNIQUE
        constraint is the real guarantee; this just avoids raising on replays."""
        conds = [self.table.c[c] == row[c] for c in key_cols]
        if self.count(*conds):
            return False
        self.conn.execute(insert(self.table).values(tenant=self.tenant, **row))
        return True

    def _clear(self) -> None:
        self.conn.execute(delete(self.table).where(*self._where()))


class BatchRepository(TenantRepository):
    table = t.batches

    def find(self, kind: str, content_hash: str) -> int | None:
        row = self.conn.execute(select(self.table.c.id).where(*self._where(
            self.table.c.kind == kind, self.table.c.content_hash == content_hash))).first()
        return row.id if row else None

    def create(self, kind: str, content_hash: str, n_records: int) -> int:
        return self.conn.execute(insert(self.table).values(
            tenant=self.tenant, kind=kind, content_hash=content_hash,
            received_at=_now(), n_records=n_records)).inserted_primary_key[0]

    def finalize(self, batch_id: int, new: int, duplicates: int, quarantined: int) -> None:
        self.conn.execute(self.table.update().where(*self._where(self.table.c.id == batch_id))
                          .values(n_new=new, n_duplicate=duplicates, n_quarantined=quarantined))


class SourceRecordRepository(TenantRepository):
    table = t.source_records

    def add(self, version: SourceVersion, batch_id: int) -> bool:
        return self._insert_if_absent({
            "member_id": version.record.member_id, "content_hash": version.content_hash,
            "snapshot_date": version.snapshot_date, "data": version.record.to_dict(),
            "flags": list(version.flags), "batch_id": batch_id}, "content_hash")

    def all(self) -> list[SourceVersion]:
        rows = self.conn.execute(select(self.table).where(*self._where()))
        return [SourceVersion(MemberRecord.from_dict(r.data), r.snapshot_date,
                              r.content_hash, tuple(r.flags)) for r in rows]


class QuarantineRepository(TenantRepository):
    table = t.quarantine

    def add(self, kind: str, content_hash: str, reasons: tuple[str, ...], payload,
            batch_id: int) -> bool:
        return self._insert_if_absent({
            "kind": kind, "content_hash": content_hash, "reasons": list(reasons),
            "payload": payload, "batch_id": batch_id, "created_at": _now()}, "content_hash")

    def reason_counts(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for (reasons,) in self.conn.execute(select(self.table.c.reasons).where(*self._where())):
            for r in reasons:
                counts[r] = counts.get(r, 0) + 1
        return counts


class ClaimRepository(TenantRepository):
    table = t.claims

    def add(self, claim: ClaimRecord, content_hash: str) -> bool:
        return self._insert_if_absent({"member_id": claim.member_id,
                                       "content_hash": content_hash,
                                       "data": claim.to_dict()}, "content_hash")

    def all(self) -> list[ClaimRecord]:
        rows = self.conn.execute(select(self.table.c.data).where(*self._where()))
        return [ClaimRecord.from_dict(r.data) for r in rows]


class GoldenRepository(TenantRepository):
    """Stores golden members as JSON read models plus a few indexed columns."""
    table = t.golden_members

    def replace_all(self, goldens: list[GoldenMember]) -> None:
        self._clear()
        for g in goldens:
            self.conn.execute(insert(self.table).values(
                tenant=self.tenant, golden_id=g.golden_id,
                care_manager_key=self.care_manager_key(g.care_manager),
                suppressed=g.suppressed, score=g.priority.score if g.priority else None,
                data=g.to_dict()))

    @staticmethod
    def care_manager_key(name: str | None) -> str | None:
        return name.strip().casefold() if name and name.strip() else None

    def get(self, golden_id: str) -> dict | None:
        row = self.conn.execute(select(self.table.c.data).where(
            *self._where(self.table.c.golden_id == golden_id))).first()
        return row.data if row else None

    def list_contactable(self, care_manager: str | None = None) -> list[dict]:
        conds = [self.table.c.suppressed.is_(False)]
        if care_manager:
            conds.append(self.table.c.care_manager_key == self.care_manager_key(care_manager))
        stmt = select(self.table.c.data).where(*self._where(*conds)).order_by(self.table.c.golden_id)
        return [r.data for r in self.conn.execute(stmt)]

    def worklist(self, care_manager: str, limit: int) -> list[dict]:
        stmt = (select(self.table.c.data).where(*self._where(
            self.table.c.suppressed.is_(False), self.table.c.score.is_not(None),
            self.table.c.care_manager_key == self.care_manager_key(care_manager)))
            .order_by(self.table.c.score.desc(), self.table.c.golden_id).limit(limit))
        return [r.data for r in self.conn.execute(stmt)]

    def all(self) -> list[dict]:
        return [r.data for r in self.conn.execute(select(self.table.c.data).where(*self._where()))]


class LinkRepository(TenantRepository):
    table = t.member_links

    def replace_all(self, links: dict[str, str]) -> None:
        self._clear()
        for member_id, golden_id in sorted(links.items()):
            self.conn.execute(insert(self.table).values(
                tenant=self.tenant, member_id=member_id, golden_id=golden_id))

    def golden_for(self, member_id: str) -> str | None:
        row = self.conn.execute(select(self.table.c.golden_id).where(
            *self._where(self.table.c.member_id == member_id))).first()
        return row.golden_id if row else None

    def as_map(self) -> dict[str, str]:
        return {r.member_id: r.golden_id for r in self.conn.execute(
            select(self.table).where(*self._where()))}


class ReviewRepository(TenantRepository):
    table = t.review_queue

    def replace_all(self, items: list[ReviewItem]) -> None:
        self._clear()
        for r in items:
            self.conn.execute(insert(self.table).values(
                tenant=self.tenant, member_a=r.member_a, member_b=r.member_b, reason=r.reason))

    def all(self) -> list[ReviewItem]:
        return [ReviewItem(r.member_a, r.member_b, r.reason) for r in self.conn.execute(
            select(self.table).where(*self._where()).order_by(self.table.c.id))]


class ReviewResolutionRepository(TenantRepository):
    """Human identity decisions. Kept across rebuilds (never cleared)."""
    table = t.review_resolutions

    def save(self, member_a: str, member_b: str, decision: str) -> None:
        a, b = sorted((member_a, member_b))
        conds = (self.table.c.member_a == a, self.table.c.member_b == b)
        if self.count(*conds):
            self.conn.execute(self.table.update().where(*self._where(*conds))
                              .values(decision=decision, resolved_at=_now()))
        else:
            self.conn.execute(insert(self.table).values(
                tenant=self.tenant, member_a=a, member_b=b, decision=decision, resolved_at=_now()))

    def as_map(self) -> dict[tuple[str, str], str]:
        return {(r.member_a, r.member_b): r.decision
                for r in self.conn.execute(select(self.table).where(*self._where()))}


class AuditRepository(TenantRepository):
    table = t.merge_audit

    def replace_all(self, entries: list[MergeAuditEntry]) -> None:
        self._clear()
        for e in entries:
            self.conn.execute(insert(self.table).values(
                tenant=self.tenant, golden_id=e.golden_id, entry=e.to_dict()))

    def for_golden(self, golden_id: str) -> list[dict]:
        return [r.entry for r in self.conn.execute(select(self.table.c.entry).where(
            *self._where(self.table.c.golden_id == golden_id)))]


class TenantStateRepository(TenantRepository):
    table = t.tenant_state

    def touch(self, rebuilt: bool) -> None:
        values = {"last_ingest_at": _now()}
        if rebuilt:
            values["last_rebuild_at"] = _now()
        if self.count():
            self.conn.execute(self.table.update().where(*self._where()).values(**values))
        else:
            self.conn.execute(insert(self.table).values(tenant=self.tenant, **values))

    def get(self) -> dict:
        row = self.conn.execute(select(self.table).where(*self._where())).first()
        fmt = lambda v: v.isoformat() if v else None
        return {"last_ingest_at": fmt(row.last_ingest_at) if row else None,
                "last_rebuild_at": fmt(row.last_rebuild_at) if row else None}
