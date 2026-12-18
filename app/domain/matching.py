"""Identity matching. The Matcher protocol lets the rule be swapped (e.g. a
probabilistic matcher) without touching the merge engine (OCP/DIP).

DemographicMatcher is deliberately conservative: a false merge puts one
person's PHI in another's record; a missed merge is recoverable. The export has
no DOB or address, and phones are shared by households, so:

  AUTO_MERGE = same last name + birth_year + sex + nickname-compatible first
               name + same valid phone
  REVIEW     = all of that except the phone (missing or different)
  NO_MATCH   = anything else
"""
from typing import Hashable, Protocol

from app.domain.models import MatchDecision, MemberRecord
from app.domain.normalize import first_names_compatible, norm_name


class Matcher(Protocol):
    rule_name: str

    def blocking_key(self, record: MemberRecord) -> Hashable:
        """Only records sharing a key are compared (avoids O(n^2))."""

    def decide(self, a: MemberRecord, b: MemberRecord) -> MatchDecision: ...

    def could_be_same_person(self, a: MemberRecord, b: MemberRecord) -> bool:
        """Weaker check used to reject transitive chains inside a cluster."""


class DemographicMatcher:
    rule_name = "last+birth_year+sex+nickname_first+same_phone"

    def blocking_key(self, record: MemberRecord) -> Hashable:
        return norm_name(record.last_name), record.birth_year, record.sex

    def could_be_same_person(self, a: MemberRecord, b: MemberRecord) -> bool:
        return first_names_compatible(a.first_name, b.first_name)

    def decide(self, a: MemberRecord, b: MemberRecord) -> MatchDecision:
        same_identity = (
            a.birth_year == b.birth_year
            and norm_name(a.last_name) != "" and norm_name(a.last_name) == norm_name(b.last_name)
            and a.sex is not None and a.sex == b.sex
            and self.could_be_same_person(a, b)
        )
        if not same_identity:
            return MatchDecision.NO_MATCH
        if a.phone and a.phone == b.phone:
            return MatchDecision.AUTO_MERGE
        return MatchDecision.REVIEW
