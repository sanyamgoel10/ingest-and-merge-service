"""MergeEngine: clusters source records into golden members.

The output is a pure, deterministic function of the *set* of source versions,
never of arrival order. That is what makes replays no-ops and lets late or
out-of-order data converge to the same answer.

Collaborators are injected (DIP): a Matcher decides identity, a
SurvivorshipPolicy decides field values, and an id strategy names the result.
"""
import hashlib
from itertools import combinations
from typing import Callable

from app.domain.matching import Matcher
from app.domain.models import (MatchDecision, MergeAuditEntry, MergeResult, ReviewItem,
                               SourceVersion)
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

    def merge(self, tenant: str, versions: list[SourceVersion]) -> MergeResult:
        by_member = self._group_by_member(versions)
        latest = {mid: vs[-1].record for mid, vs in by_member.items()}

        clusters, reviews = self._cluster(latest)
        goldens, links, audit = [], {}, []
        for member_ids in sorted(clusters):
            gid = self.golden_id(tenant, member_ids)
            cluster_versions = [v for m in member_ids for v in by_member[m]]
            golden = self.survivorship.build(gid, member_ids, cluster_versions)
            goldens.append(golden)
            links.update({m: gid for m in member_ids})
            if len(member_ids) > 1:
                audit.append(MergeAuditEntry(
                    golden_id=gid, decision=MatchDecision.AUTO_MERGE.value,
                    member_ids=tuple(member_ids), rule=self.matcher.rule_name,
                    survivor_rule=self.survivorship.rule_name,
                    flags=tuple(f for f in golden.data_quality_flags if "conflict" in f)))
        reviews.sort(key=lambda r: (r.member_a, r.member_b))
        return MergeResult(goldens, links, reviews, audit)

    @staticmethod
    def _group_by_member(versions: list[SourceVersion]) -> dict[str, list[SourceVersion]]:
        out: dict[str, list[SourceVersion]] = {}
        for v in versions:
            out.setdefault(v.record.member_id, []).append(v)
        for vs in out.values():
            vs.sort(key=recency_key)
        return out

    def _cluster(self, latest) -> tuple[list[list[str]], list[ReviewItem]]:
        blocks: dict = {}
        for mid, rec in latest.items():
            blocks.setdefault(self.matcher.blocking_key(rec), []).append(mid)

        uf, reviews = _UnionFind(latest), []
        for mids in blocks.values():
            for a, b in combinations(sorted(mids), 2):
                decision = self.matcher.decide(latest[a], latest[b])
                if decision is MatchDecision.AUTO_MERGE:
                    uf.union(a, b)
                elif decision is MatchDecision.REVIEW:
                    reviews.append(ReviewItem(a, b, "name_year_sex_match_without_shared_phone"))

        raw: dict[str, list[str]] = {}
        for mid in latest:
            raw.setdefault(uf.find(mid), []).append(mid)

        clusters = []
        for mids in raw.values():
            mids.sort()
            if all(self.matcher.could_be_same_person(latest[a], latest[b])
                   for a, b in combinations(mids, 2)):
                clusters.append(mids)
            else:  # transitive chain (Alejandro ~ Alex ~ Alexander): split, ask a human
                clusters.extend([m] for m in mids)
                reviews.extend(ReviewItem(a, b, "transitive_chain_split")
                               for a, b in combinations(mids, 2))
        return clusters, reviews
