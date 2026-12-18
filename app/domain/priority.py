"""Worklist priority. Explainable: every score comes with its reasons.

Excluded (never on a worklist): do_not_contact, deceased, no open gaps.

score = risk_score
      + per_gap for each open gap not pending a recent claim
      + staleness: never contacted -> never_contacted, else days_since/staleness_days (capped 1)
      - recent_reach_penalty if reached within recent_reach_days
      - bad_contact_penalty if no usable phone or last outcome was wrong_number
Ties break on golden_id (in the query) so ordering is deterministic.

Claims: Andre said carry Corvana's gap status, not recompute HEDIS. A claim that
hints a gap may be closed does NOT close it; it stops that gap adding priority
and is surfaced as "verify before outreach".
"""
from dataclasses import dataclass, field
from datetime import date, datetime

from app.domain.models import ClaimRecord, GoldenMember, PriorityResult


@dataclass(frozen=True)
class PriorityWeights:
    per_gap: float = 0.75
    never_contacted: float = 1.0
    staleness_days: int = 60
    recent_reach_days: int = 14
    recent_reach_penalty: float = 1.0
    bad_contact_penalty: float = 1.0


@dataclass(frozen=True)
class ClaimHintPolicy:
    """claim code -> gap it may close."""
    hints: dict[str, str] = field(default_factory=lambda: {"A1C-LAB": "GSD"})

    def pending_gaps(self, open_gaps: list[str], claims: list[ClaimRecord]) -> dict[str, ClaimRecord]:
        out = {}
        for claim in claims:
            gap = self.hints.get(claim.code)
            if gap and gap in open_gaps:
                out[gap] = claim
        return out


class PriorityScorer:
    def __init__(self, as_of: date, weights: PriorityWeights = PriorityWeights(),
                 claim_policy: ClaimHintPolicy = ClaimHintPolicy()) -> None:
        self.as_of = as_of
        self.w = weights
        self.claim_policy = claim_policy

    def score(self, g: GoldenMember, claims: list[ClaimRecord] = ()) -> PriorityResult:
        if g.suppressed:
            return PriorityResult(False, excluded_reason=",".join(g.suppression_reasons))
        if not g.open_gaps:
            return PriorityResult(False, excluded_reason="no_open_gaps")

        w, reasons = self.w, []
        risk = g.risk_score or 0.0
        total = risk
        reasons.append(f"risk_score {risk:.2f}")

        pending = self.claim_policy.pending_gaps(g.open_gaps, list(claims))
        counted = [gap for gap in g.open_gaps if gap not in pending]
        total += w.per_gap * len(counted)
        reasons.append(f"{len(counted)} open gap(s) x{w.per_gap}")
        for gap, claim in sorted(pending.items()):
            reasons.append(f"{gap}: {claim.code} claim received {claim.received_date}"
                           " - verify before outreach")

        if not g.last_contact_at:
            total += w.never_contacted
            reasons.append(f"never contacted +{w.never_contacted}")
        else:
            days = (self.as_of - datetime.fromisoformat(g.last_contact_at).date()).days
            stale = min(max(days, 0) / w.staleness_days, 1.0)
            total += stale
            reasons.append(f"last contact {days}d ago +{stale:.2f}")
            if g.last_contact_outcome == "reached" and days <= w.recent_reach_days:
                total -= w.recent_reach_penalty
                reasons.append(f"reached in last {w.recent_reach_days}d -{w.recent_reach_penalty}")

        needs_contact_info = not g.phone or g.last_contact_outcome == "wrong_number"
        if needs_contact_info:
            total -= w.bad_contact_penalty
            reasons.append(f"no usable phone / wrong number -{w.bad_contact_penalty}")

        return PriorityResult(True, round(total, 3), tuple(reasons),
                              tuple(sorted(pending)), needs_contact_info)
