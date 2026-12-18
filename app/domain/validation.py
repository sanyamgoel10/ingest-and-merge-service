"""Validators turn raw export rows into domain records or quarantine reasons.

Each validator has one job (SRP) and the same `validate(raw) -> ValidationResult`
shape, so the ingestion service can treat them interchangeably (LSP).
"""
from typing import Protocol, TypeVar

from app.domain.models import (KNOWN_GAPS, ClaimRecord, ContactPrefs, MemberRecord,
                               ValidationResult)
from app.domain.normalize import norm_phone, parse_date, parse_ts

T_co = TypeVar("T_co", covariant=True)


class Validator(Protocol[T_co]):
    def validate(self, raw: object) -> ValidationResult[T_co]: ...


def _opt_bool(value) -> bool | None:
    return value if isinstance(value, bool) else None


def _blank(value) -> bool:
    return value is None or (isinstance(value, str) and value.strip() == "")


class MemberValidator:
    """Fatal problems -> reasons (quarantine). Fixable problems -> flags (kept)."""

    def __init__(self, max_birth_year: int) -> None:
        self.max_birth_year = max_birth_year

    def validate(self, raw: object) -> ValidationResult[MemberRecord]:
        if not isinstance(raw, dict):
            return ValidationResult(None, ("not_an_object",))
        reasons: list[str] = []
        flags: list[str] = []

        member_id = raw.get("member_id")
        if not isinstance(member_id, str) or _blank(member_id):
            reasons.append("missing_member_id")
        first, last = raw.get("first_name"), raw.get("last_name")
        if not isinstance(first, str) or _blank(first):
            reasons.append("missing_first_name")
        if not isinstance(last, str) or _blank(last):
            reasons.append("missing_last_name")

        birth_year = raw.get("birth_year")
        if (isinstance(birth_year, bool) or not isinstance(birth_year, int)
                or not 1900 <= birth_year <= self.max_birth_year):
            reasons.append("invalid_birth_year")

        sex = raw.get("sex").strip().upper() if isinstance(raw.get("sex"), str) else None
        if sex not in ("M", "F"):
            flags.append("unknown_sex")
            sex = None

        gaps = raw.get("open_gaps")
        if not isinstance(gaps, list):
            reasons.append("invalid_open_gaps")
            gaps = []
        if any(g not in KNOWN_GAPS for g in gaps):
            flags.append("unknown_gap_code_dropped")
        open_gaps = tuple(sorted({g for g in gaps if g in KNOWN_GAPS}))

        last_contact, assumed_utc = parse_ts(raw.get("last_contact_at"))
        if not _blank(raw.get("last_contact_at")) and last_contact is None:
            reasons.append("unparseable_last_contact_at")
        if assumed_utc:
            flags.append("timestamp_without_offset_assumed_utc")

        prefs = raw.get("contact_prefs")
        if not isinstance(prefs, dict) or not isinstance(prefs.get("do_not_contact"), bool):
            # Consent can't be established => keep it off any outreach list.
            reasons.append("invalid_contact_prefs")
            prefs = {}

        deceased = parse_date(raw.get("deceased_date"))
        if not _blank(raw.get("deceased_date")) and deceased is None:
            reasons.append("unparseable_deceased_date")

        risk = raw.get("risk_score")
        if isinstance(risk, bool) or not isinstance(risk, (int, float)):
            if risk is not None:
                flags.append("invalid_risk_score")
            risk = None

        phone = norm_phone(raw.get("phone"))
        if phone is None:
            flags.append("invalid_phone")

        if reasons:
            return ValidationResult(None, tuple(reasons), tuple(flags))
        return ValidationResult(MemberRecord(
            member_id=member_id.strip(),
            first_name=first.strip(),
            last_name=last.strip(),
            sex=sex,
            birth_year=birth_year,
            preferred_language=raw.get("preferred_language"),
            phone=phone,
            care_manager=(raw.get("care_manager") or "").strip() or None,
            risk_score=float(risk) if risk is not None else None,
            open_gaps=open_gaps,
            last_contact_at=last_contact.isoformat() if last_contact else None,
            last_contact_outcome=raw.get("last_contact_outcome"),
            contact_prefs=ContactPrefs(_opt_bool(prefs.get("phone")), _opt_bool(prefs.get("sms")),
                                       prefs["do_not_contact"]),
            deceased_date=deceased.isoformat() if deceased else None,
        ), (), tuple(flags))


class ClaimValidator:
    def validate(self, raw: object) -> ValidationResult[ClaimRecord]:
        if not isinstance(raw, dict):
            return ValidationResult(None, ("not_an_object",))
        reasons: list[str] = []
        if not isinstance(raw.get("member_id"), str) or _blank(raw.get("member_id")):
            reasons.append("missing_member_id")
        if not isinstance(raw.get("code"), str) or _blank(raw.get("code")):
            reasons.append("missing_code")
        service_date = parse_date(raw.get("service_date"))
        if service_date is None:
            reasons.append("invalid_service_date")
        if reasons:
            return ValidationResult(None, tuple(reasons))
        received = parse_date(raw.get("received_date"))
        return ValidationResult(ClaimRecord(
            member_id=raw["member_id"].strip(),
            code=raw["code"].strip(),
            service_date=service_date.isoformat(),
            received_date=received.isoformat() if received else None,
            note=raw.get("note"),
        ))
