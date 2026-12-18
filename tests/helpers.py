from app.domain.hashing import content_hash
from app.domain.models import SourceVersion
from app.domain.validation import MemberValidator


def member(mid, first="Robert", last="Smith", by=1970, sex="M", phone="(503) 555-0142",
           cm="Dube N.", risk=1.0, gaps=("EED",), lca="2026-11-01T10:00:00Z",
           outcome="voicemail", dnc=False, deceased=None):
    """Raw export row, shaped like members_page_N.json."""
    return {"member_id": mid, "first_name": first, "last_name": last, "sex": sex,
            "birth_year": by, "preferred_language": "en", "phone": phone, "care_manager": cm,
            "risk_score": risk, "open_gaps": list(gaps), "last_contact_at": lca,
            "last_contact_outcome": outcome,
            "contact_prefs": {"phone": True, "sms": False, "do_not_contact": dnc},
            "deceased_date": deceased}


def page(records, snapshot="2026-12-09"):
    return {"snapshot_date": snapshot, "page": 1, "data": records}


def version(raw, snapshot="2026-12-09") -> SourceVersion:
    result = MemberValidator(max_birth_year=2026).validate(raw)
    assert result.ok, result.reasons
    return SourceVersion(result.value, snapshot, content_hash(raw), result.flags)
