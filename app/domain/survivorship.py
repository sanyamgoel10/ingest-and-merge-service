"""Survivorship: which value wins when a cluster's source records disagree.

  * Event time (Andre, v2 cutover): v2 rows carry `source_updated_at`; v1 rows
    have no update timestamp, so they count as their export snapshot time
    (snapshot_date at 00:00 UTC). All compared in UTC.
  * Versions are ordered by event time; ties fall back to last_contact_at, then
    source member_id, then content hash (stable, arbitrary).
  * Each field takes the newest non-null value; which version supplied it is
    recorded in field_sources (provenance).
  * open_gaps: newest version wins; if versions tie on event time and disagree,
    take the union (never silently drop an open gap) and flag it.
  * do_not_contact and deceased are sticky: any version says so => golden does.
    Most restrictive always wins (Mei's rule).
"""
from app.domain.models import ContactPrefs, GoldenMember, SourceVersion

_OLDEST = ""  # sorts before any ISO timestamp

SURVIVING_FIELDS = (
    "first_name", "last_name", "sex", "birth_year", "preferred_language", "phone",
    "care_manager", "risk_score", "last_contact_at", "last_contact_outcome",
)


def event_time(v: SourceVersion) -> str:
    if v.record.source_updated_at:
        return v.record.source_updated_at
    if v.snapshot_date:
        return f"{v.snapshot_date}T00:00:00+00:00"
    return _OLDEST


def recency_key(v: SourceVersion) -> tuple:
    return (event_time(v), v.record.last_contact_at or _OLDEST, v.record.member_id, v.content_hash)


class SurvivorshipPolicy:
    rule_name = ("newest event time per field (v2 source_updated_at, v1 snapshot); "
                 "do_not_contact and deceased sticky")

    def build(self, golden_id: str, member_ids: list[str],
              versions: list[SourceVersion]) -> GoldenMember:
        newest_first = sorted(versions, key=recency_key, reverse=True)
        tied_newest = [v for v in newest_first if event_time(v) == event_time(newest_first[0])]
        flags: list[str] = []

        golden = GoldenMember(golden_id=golden_id, source_member_ids=sorted(member_ids))
        for name in SURVIVING_FIELDS + ("deceased_date",):
            winner = next((v for v in newest_first if getattr(v.record, name) is not None), None)
            setattr(golden, name, getattr(winner.record, name) if winner else None)
            if winner:
                golden.field_sources[name] = self._source(winner)
        golden.open_gaps = self._resolve_gaps(newest_first, tied_newest, flags)
        golden.field_sources["open_gaps"] = self._source(newest_first[0])
        if len({v.record.care_manager for v in tied_newest}) > 1:
            flags.append("care_manager_conflict")

        dnc_versions = [v for v in versions if v.record.contact_prefs.do_not_contact]
        golden.contact_prefs = ContactPrefs(
            self._newest_pref(newest_first, "phone"), self._newest_pref(newest_first, "sms"),
            bool(dnc_versions))
        golden.field_sources["do_not_contact"] = (
            self._source(sorted(dnc_versions, key=recency_key)[-1]) if dnc_versions
            else self._source(newest_first[0]))

        golden.suppression_reasons = (["do_not_contact"] if dnc_versions else []) + \
                                     (["deceased"] if golden.deceased_date else [])
        golden.suppressed = bool(golden.suppression_reasons)
        golden.data_quality_flags = self._merge_flags(flags, newest_first)
        return golden

    @staticmethod
    def _source(v: SourceVersion) -> dict:
        return {"source": v.record.member_id, "schema_version": v.record.schema_version}

    @staticmethod
    def _newest_pref(newest_first, channel: str):
        return next((getattr(v.record.contact_prefs, channel) for v in newest_first
                     if getattr(v.record.contact_prefs, channel) is not None), None)

    @staticmethod
    def _resolve_gaps(newest_first, tied_newest, flags) -> list[str]:
        gap_sets = {v.record.open_gaps for v in tied_newest}
        if len(gap_sets) > 1:
            flags.append("open_gaps_conflict_union_taken")
            return sorted(set().union(*gap_sets))
        return list(newest_first[0].record.open_gaps)

    @staticmethod
    def _merge_flags(own: list[str], versions: list[SourceVersion]) -> list[str]:
        out = list(own)
        for v in sorted(versions, key=recency_key):
            for flag in v.flags:
                if flag not in out:
                    out.append(flag)
        return out
