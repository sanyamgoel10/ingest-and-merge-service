"""Survivorship: which value wins when a cluster's source records disagree.

  * Versions are ordered by event time = last_contact_at (UTC). A record with
    no logged contact has no event time and sorts oldest. Ties: later
    snapshot_date, then higher source member_id, then content hash (stable).
  * Each field takes the newest non-null value.
  * open_gaps: newest version wins; if versions tie on the newest event time
    and disagree, take the union (never silently drop an open gap) and flag it.
  * do_not_contact and deceased are sticky: any version says so => golden does.
"""
from app.domain.models import ContactPrefs, GoldenMember, SourceVersion

_OLDEST = ""  # sorts before any ISO timestamp

SURVIVING_FIELDS = (
    "first_name", "last_name", "sex", "birth_year", "preferred_language", "phone",
    "care_manager", "risk_score", "last_contact_at", "last_contact_outcome",
)


def recency_key(v: SourceVersion) -> tuple:
    return (v.record.last_contact_at or _OLDEST, v.snapshot_date or _OLDEST,
            v.record.member_id, v.content_hash)


class SurvivorshipPolicy:
    rule_name = "newest last_contact_at per field; do_not_contact and deceased sticky"

    def build(self, golden_id: str, member_ids: list[str],
              versions: list[SourceVersion]) -> GoldenMember:
        newest_first = sorted(versions, key=recency_key, reverse=True)
        tied_newest = self._tied_newest(newest_first)
        flags: list[str] = []

        golden = GoldenMember(golden_id=golden_id, source_member_ids=sorted(member_ids))
        for name in SURVIVING_FIELDS:
            setattr(golden, name, self._newest_non_null(newest_first, name))
        golden.open_gaps = self._resolve_gaps(newest_first, tied_newest, flags)
        if len({v.record.care_manager for v in tied_newest}) > 1:
            flags.append("care_manager_conflict")

        newest_prefs = newest_first[0].record.contact_prefs
        dnc = any(v.record.contact_prefs.do_not_contact for v in versions)
        golden.contact_prefs = ContactPrefs(newest_prefs.phone, newest_prefs.sms, dnc)
        golden.deceased_date = self._newest_non_null(newest_first, "deceased_date")

        golden.suppression_reasons = (["do_not_contact"] if dnc else []) + \
                                     (["deceased"] if golden.deceased_date else [])
        golden.suppressed = bool(golden.suppression_reasons)
        golden.data_quality_flags = self._merge_flags(flags, newest_first)
        return golden

    @staticmethod
    def _newest_non_null(newest_first: list[SourceVersion], name: str):
        return next((getattr(v.record, name) for v in newest_first
                     if getattr(v.record, name) is not None), None)

    @staticmethod
    def _tied_newest(newest_first: list[SourceVersion]) -> list[SourceVersion]:
        top = newest_first[0].record.last_contact_at or _OLDEST
        return [v for v in newest_first if (v.record.last_contact_at or _OLDEST) == top]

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
