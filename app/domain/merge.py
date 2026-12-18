"""MergeEngine: clusters source records into golden members.

The output is a pure, deterministic function of the *set* of source versions,
never of arrival order. That is what makes replays no-ops and lets late or
out-of-order data converge to the same answer.

Collaborators are injected (DIP): a Matcher decides identity, a
SurvivorshipPolicy decides field values, and an id strategy names the result.
Human review decisions are an input too, so they survive every rebuild:
same_person forces a merge, different_people keeps a pair apart; either way
the pair leaves the review queue.
"""
import hashlib
from itertools import combinations
from typing import Callable

from app.domain.matching import Matcher
from app.domain.models import (MatchDecision, MergeAuditEntry, MergeResult, ReviewDecision,
                               ReviewItem, SourceVersion)

Resolutions = dict[tuple[str, str], str]  # sorted (member_a, member_b) -> ReviewDecision value
from app.domain.survivorship import SurvivorshipPolicy, recency_key


def hashed_golden_id(tenant: str, member_ids: list[str]) -> str:
    """Opaque id: safe in URLs, reveals no member identifier."""
    anchor = min(member_ids)
    return "gm_" + hashlib.sha256(f"{tenant}|{anchor}".encode()).hexdigest()[:16]


class _UnionFind:
    def __init__(self, items) -> None:
        self.parent = {i: i for i in items}

    def find(self, x):
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def union(self, a, b) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.parent[max(ra, rb)] = min(ra, rb)


class MergeEngine:
    def __init__(self, matcher: Matcher, survivorship: SurvivorshipPolicy,
                 golden_id: Callable[[str, list[str]], str] = hashed_golden_id) -> None:
        self.matcher = matcher
        self.survivorship = survivorship
        self.golden_id = golden_id

    def merge(self, tenant: str, versions: list[SourceVersion],
              resolutions: Resolutions | None = None) -> MergeResult:
        resolutions = resolutions or {}
        by_key, collisions = self._group_by_source_key(versions)
        latest = {key: vs[-1].record for key, vs in by_key.items()}

        clusters, reviews = self._cluster(latest, resolutions)
        goldens, links, audit = [], {}, []
        for keys in sorted(clusters):
            gid = self.golden_id(tenant, keys)
            cluster_versions = [v for k in keys for v in by_key[k]]
            golden = self.survivorship.build(gid, keys, cluster_versions)
            goldens.append(golden)
            links.update({k: gid for k in keys})
            if len(keys) > 1:
                audit.append(MergeAuditEntry(
                    golden_id=gid, decision=MatchDecision.AUTO_MERGE.value,
                    member_ids=tuple(keys), rule=self.matcher.rule_name,
                    survivor_rule=self.survivorship.rule_name,
                    flags=tuple(f for f in golden.data_quality_flags if "conflict" in f)))
        self._hold_id_collisions(collisions, goldens, links, reviews, resolutions)
        reviews.sort(key=lambda r: (r.member_a, r.member_b))
        return MergeResult(goldens, links, reviews, audit)

    def _group_by_source_key(self, versions: list[SourceVersion]):
        """Group versions by source id, guarding against id reuse.

        v2's member_ref maps to v1's member_id, but the overlap delivery reuses
        ids for different people. A same-id version whose identity (last name,
        birth year, sex) differs from the id's established identity is kept
        under a separate source key "<id>@v<schema>" instead of overwriting
        that person's record.
        """
        by_id: dict[str, list[SourceVersion]] = {}
        for v in versions:
            by_id.setdefault(v.record.member_id, []).append(v)

        by_key: dict[str, list[SourceVersion]] = {}
        collisions: list[tuple[str, str]] = []
        for mid, vs in by_id.items():
            # Established identity: lowest schema version, then oldest record.
            anchor = min(vs, key=lambda v: (v.record.schema_version, recency_key(v)))
            identity = self.matcher.blocking_key(anchor.record)
            for v in vs:
                key = mid
                if self.matcher.blocking_key(v.record) != identity:
                    key = f"{mid}@v{v.record.schema_version}"
                    if (mid, key) not in collisions:
                        collisions.append((mid, key))
                by_key.setdefault(key, []).append(v)
        for vs in by_key.values():
            vs.sort(key=recency_key)
        return by_key, collisions

    @staticmethod
    def _hold_id_collisions(collisions, goldens, links, reviews, resolutions) -> None:
        """Most restrictive wins: if the other person on a reused id is revoked
        or deceased, hold the established member from outreach too, until a
        human resolves which person the id really belongs to."""
        by_gid = {g.golden_id: g for g in goldens}
        for mid, alt in sorted(collisions):
            if tuple(sorted((mid, alt))) in resolutions:
                continue  # decided by a human: merged, or confirmed different people
            reviews.append(ReviewItem(mid, alt, "same_id_different_identity"))
            primary, other = by_gid.get(links.get(mid)), by_gid.get(links.get(alt))
            if primary and other and other.suppressed and not primary.suppressed:
                primary.suppressed = True
                primary.suppression_reasons.append("identity_conflict_hold")
                primary.data_quality_flags.append("id_reused_by_other_person")

    def _cluster(self, latest, resolutions: Resolutions) -> tuple[list[list[str]], list[ReviewItem]]:
        blocks: dict = {}
        for mid, rec in latest.items():
            blocks.setdefault(self.matcher.blocking_key(rec), []).append(mid)

        uf, reviews = _UnionFind(latest), []
        for mids in blocks.values():
            for a, b in combinations(sorted(mids), 2):
                decision = self.matcher.decide(latest[a], latest[b])
                if decision is MatchDecision.AUTO_MERGE:
                    uf.union(a, b)
                elif decision is MatchDecision.REVIEW and (a, b) not in resolutions:
                    reviews.append(ReviewItem(a, b, "name_year_sex_match_without_shared_phone"))
        confirmed = {pair for pair, d in resolutions.items()
                     if d == ReviewDecision.SAME_PERSON.value and all(k in latest for k in pair)}
        for a, b in confirmed:
            uf.union(a, b)

        raw: dict[str, list[str]] = {}
        for mid in latest:
            raw.setdefault(uf.find(mid), []).append(mid)

        clusters = []
        for mids in raw.values():
            mids.sort()
            if all(self.matcher.could_be_same_person(latest[a], latest[b]) or (a, b) in confirmed
                   for a, b in combinations(mids, 2)):
                clusters.append(mids)
            else:  # transitive chain (Alejandro ~ Alex ~ Alexander): split, ask a human
                clusters.extend([m] for m in mids)
                reviews.extend(ReviewItem(a, b, "transitive_chain_split")
                               for a, b in combinations(mids, 2) if (a, b) not in resolutions)
        return clusters, reviews
