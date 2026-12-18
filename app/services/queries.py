"""Read side. Every method takes a tenant and goes through tenant-scoped repos."""
from dataclasses import dataclass

from app.persistence.unit_of_work import UnitOfWorkFactory
from app.services.views import member_view, worklist_item


@dataclass(frozen=True)
class SearchFilters:
    care_manager: str | None = None
    open_gap: str | None = None
    name: str | None = None
    needs_contact_info: bool | None = None
    limit: int = 50
    offset: int = 0


class MemberQueryService:
    MAX_PAGE = 200

    def __init__(self, uow_factory: UnitOfWorkFactory) -> None:
        self.uow_factory = uow_factory

    def lookup(self, tenant: str, member_id: str | None = None,
               golden_id: str | None = None) -> dict | None:
        with self.uow_factory.read(tenant) as uow:
            gid = uow.links.golden_for(member_id) if member_id else golden_id
            golden = uow.goldens.get(gid) if gid else None
            if golden is None:
                return None
            view = member_view(golden)
            if view["contactable"]:
                view["merge_audit"] = uow.audit.for_golden(gid)
            return view

    def search(self, tenant: str, f: SearchFilters) -> dict:
        """Suppressed members are never returned by search."""
        with self.uow_factory.read(tenant) as uow:
            rows = uow.goldens.list_contactable(f.care_manager)
        if f.open_gap:
            rows = [g for g in rows if f.open_gap in g["open_gaps"]]
        if f.name:
            needle = f.name.casefold()
            rows = [g for g in rows if needle in f"{g['first_name']} {g['last_name']}".casefold()]
        if f.needs_contact_info is not None:
            rows = [g for g in rows if g["priority"]["needs_contact_info"] == f.needs_contact_info]
        limit = max(1, min(f.limit, self.MAX_PAGE))
        offset = max(0, f.offset)
        return {"total": len(rows), "items": [member_view(g) for g in rows[offset:offset + limit]]}

    def worklist(self, tenant: str, care_manager: str, limit: int) -> list[dict]:
        with self.uow_factory.read(tenant) as uow:
            rows = uow.goldens.worklist(care_manager, min(limit, self.MAX_PAGE))
        return [worklist_item(g, i + 1) for i, g in enumerate(rows)]

    def care_managers(self, tenant: str) -> list[dict]:
        with self.uow_factory.read(tenant) as uow:
            rows = uow.goldens.all()
        counts: dict[str, int] = {}
        for g in rows:
            if g.get("care_manager"):
                counts[g["care_manager"]] = counts.get(g["care_manager"], 0) + (not g["suppressed"])
        return [{"name": k, "active_members": v} for k, v in sorted(counts.items())]

    def review_queue(self, tenant: str) -> list[dict]:
        """Possible duplicates that were not auto-merged, as opaque golden ids."""
        with self.uow_factory.read(tenant) as uow:
            links = uow.links.as_map()
            items = uow.reviews.all()
        return [{"golden_a": links.get(r.member_a), "golden_b": links.get(r.member_b),
                 "reason": r.reason} for r in items]
