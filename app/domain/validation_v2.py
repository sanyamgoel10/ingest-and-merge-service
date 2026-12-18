"""Corvana member feed v2 support.

v2 renames most fields and moves consent (see data/v2/v2_field_map.md). Rather
than a second copy of the validation rules, MemberV2Adapter maps a v2 row onto
the v1 shape and reuses MemberValidator, then adds the v2-only fields. So both
versions are held to exactly the same rules (Adapter pattern).
"""
from dataclasses import replace

from app.domain.models import MemberRecord, ValidationResult
from app.domain.normalize import parse_ts
from app.domain.validation import MemberValidator

CONSENT_TO_DNC = {"granted": False, "revoked": True}
OUTCOME_ALIASES = {"left_voicemail": "voicemail"}  # v2 vocabulary -> v1


def _get(d, *path):
    for key in path:
        if not isinstance(d, dict):
            return None
        d = d.get(key)
    return d


class MemberV2Adapter:
    @staticmethod
    def to_v1(raw: dict) -> dict:
        status = _get(raw, "consent", "outreach_status")
        outcome = _get(raw, "last_touch", "outcome")
        # Unknown/missing consent -> no do_not_contact -> quarantined as invalid_contact_prefs.
        prefs = ({"do_not_contact": CONSENT_TO_DNC[status]} if status in CONSENT_TO_DNC else None)
        return {
            "member_id": raw.get("member_ref"),
            "first_name": raw.get("given_name"),
            "last_name": raw.get("family_name"),
            "sex": raw.get("sex"),
            "birth_year": raw.get("birth_year"),
            "preferred_language": raw.get("lang"),
            "phone": _get(raw, "contact", "phone"),
            "care_manager": raw.get("assigned_cm"),
            "risk_score": _get(raw, "risk", "score"),
            "open_gaps": raw.get("gaps"),
            "last_contact_at": _get(raw, "last_touch", "at"),
            "last_contact_outcome": OUTCOME_ALIASES.get(outcome, outcome),
            "contact_prefs": prefs,
            "deceased_date": raw.get("deceased_on"),
        }


class MemberV2Validator:
    def __init__(self, v1: MemberValidator) -> None:
        self.v1 = v1

    def validate(self, raw: object) -> ValidationResult[MemberRecord]:
        if not isinstance(raw, dict):
            return ValidationResult(None, ("not_an_object",))
        base = self.v1.validate(MemberV2Adapter.to_v1(raw))
        updated, assumed_utc = parse_ts(raw.get("source_updated_at"))
        reasons = list(base.reasons)
        flags = list(base.flags)
        if updated is None:
            reasons.append("missing_or_invalid_source_updated_at")
        if assumed_utc:
            flags.append("timestamp_without_offset_assumed_utc")
        if reasons:
            return ValidationResult(None, tuple(reasons), tuple(flags))
        record = replace(base.value, source_updated_at=updated.isoformat(), schema_version=2)
        return ValidationResult(record, (), tuple(flags))


class VersionedMemberValidator:
    """Routes each row by its own schema_version, so a page may mix v1 and v2.
    v2 can be switched off (rollback): its rows are then quarantined, not lost."""

    def __init__(self, v1: MemberValidator, v2: MemberV2Validator, v2_enabled: bool) -> None:
        self.v1, self.v2, self.v2_enabled = v1, v2, v2_enabled

    def validate(self, raw: object) -> ValidationResult[MemberRecord]:
        if isinstance(raw, dict) and raw.get("schema_version") == 2:
            if not self.v2_enabled:
                return ValidationResult(None, ("schema_v2_disabled",))
            return self.v2.validate(raw)
        return self.v1.validate(raw)
