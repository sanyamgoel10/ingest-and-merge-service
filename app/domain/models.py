"""Domain types. Plain dataclasses with no framework or database dependencies."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Generic, TypeVar

T = TypeVar("T")

KNOWN_GAPS = frozenset({"EED", "GSD", "BCS-E"})


@dataclass(frozen=True)
class ContactPrefs:
    phone: bool | None  # None = channel preference not supplied (v2 has none)
    sms: bool | None
    do_not_contact: bool


@dataclass(frozen=True)
class MemberRecord:
    """One validated, normalized member row from a source export."""
    member_id: str
    first_name: str
    last_name: str
    sex: str | None
    birth_year: int
    preferred_language: str | None
    phone: str | None
    care_manager: str | None
    risk_score: float | None
    open_gaps: tuple[str, ...]
    last_contact_at: str | None  # ISO-8601, UTC
    last_contact_outcome: str | None
    contact_prefs: ContactPrefs
    deceased_date: str | None
    source_updated_at: str | None = None  # ISO-8601 UTC; v2 only
    schema_version: int = 1

    def to_dict(self) -> dict:
        d = asdict(self)
        d["open_gaps"] = list(self.open_gaps)
        return d

    @classmethod
    def from_dict(cls, d: dict) -> MemberRecord:
        return cls(**{**d, "open_gaps": tuple(d["open_gaps"]),
                      "contact_prefs": ContactPrefs(**d["contact_prefs"])})


@dataclass(frozen=True)
class ClaimRecord:
    member_id: str
    code: str
    service_date: str
    received_date: str | None
    note: str | None = None

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> ClaimRecord:
        return cls(**d)


@dataclass(frozen=True)
class SourceVersion:
    """A member record as received, with provenance for survivorship."""
    record: MemberRecord
    snapshot_date: str | None
    content_hash: str
    flags: tuple[str, ...] = ()


@dataclass(frozen=True)
class ValidationResult(Generic[T]):
    value: T | None
    reasons: tuple[str, ...] = ()
    flags: tuple[str, ...] = ()

    @property
    def ok(self) -> bool:
        return self.value is not None and not self.reasons


class MatchDecision(str, Enum):
    AUTO_MERGE = "auto_merge"
    REVIEW = "review"
    NO_MATCH = "no_match"


class ReviewDecision(str, Enum):
    SAME_PERSON = "same_person"
    DIFFERENT_PEOPLE = "different_people"


@dataclass(frozen=True)
class ReviewItem:
    member_a: str
    member_b: str
    reason: str


@dataclass(frozen=True)
class MergeAuditEntry:
    golden_id: str
    decision: str
    member_ids: tuple[str, ...]
    rule: str
    survivor_rule: str
    flags: tuple[str, ...]

    def to_dict(self) -> dict:
        d = asdict(self)
        d["member_ids"], d["flags"] = list(self.member_ids), list(self.flags)
        return d


@dataclass(frozen=True)
class PriorityResult:
    eligible: bool
    score: float | None = None
    reasons: tuple[str, ...] = ()
    pending_claim_gaps: tuple[str, ...] = ()
    needs_contact_info: bool = False
    excluded_reason: str | None = None


@dataclass
class GoldenMember:
    golden_id: str
    source_member_ids: list[str] = field(default_factory=list)
    first_name: str | None = None
    last_name: str | None = None
    sex: str | None = None
    birth_year: int | None = None
    preferred_language: str | None = None
    phone: str | None = None
    care_manager: str | None = None
    risk_score: float | None = None
    last_contact_at: str | None = None
    last_contact_outcome: str | None = None
    open_gaps: list[str] = field(default_factory=list)
    contact_prefs: ContactPrefs = field(default_factory=lambda: ContactPrefs(False, False, False))
    deceased_date: str | None = None
    suppressed: bool = False
    suppression_reasons: list[str] = field(default_factory=list)
    data_quality_flags: list[str] = field(default_factory=list)
    recent_claims: list[ClaimRecord] = field(default_factory=list)
    priority: PriorityResult | None = None
    # field -> {"source": member_id, "schema_version": n}: which record won each field
    field_sources: dict[str, dict] = field(default_factory=dict)

    def to_dict(self) -> dict:
        d = asdict(self)
        if self.priority:
            d["priority"]["reasons"] = list(self.priority.reasons)
            d["priority"]["pending_claim_gaps"] = list(self.priority.pending_claim_gaps)
        return d


@dataclass
class MergeResult:
    goldens: list[GoldenMember]
    links: dict[str, str]  # source member_id -> golden_id
    reviews: list[ReviewItem]
    audit: list[MergeAuditEntry]
