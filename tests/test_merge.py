import itertools

from app.domain.matching import DemographicMatcher
from app.domain.merge import MergeEngine
from app.domain.survivorship import SurvivorshipPolicy
from tests.helpers import member, version

ENGINE = MergeEngine(DemographicMatcher(), SurvivorshipPolicy())


def merge(*raws):
    return ENGINE.merge("t", [version(r) for r in raws])


def test_nickname_duplicate_with_shared_phone_merges():
    r = merge(member("SYN-M-000001", first="Jon"), member("SYN-M-000002", first="Jonathan"))
    assert len(r.goldens) == 1
    assert r.goldens[0].source_member_ids == ["SYN-M-000001", "SYN-M-000002"]
    assert len(r.audit) == 1 and not r.reviews


def test_same_name_different_phone_goes_to_review_not_merged():
    r = merge(member("SYN-M-000001"), member("SYN-M-000002", phone="(503) 555-0199"))
    assert len(r.goldens) == 2 and len(r.reviews) == 1


def test_household_shared_phone_different_person_not_merged():
    r = merge(member("SYN-M-000001", first="Nadine"), member("SYN-M-000002", first="Alex"))
    assert len(r.goldens) == 2 and not r.reviews


def test_newest_event_time_wins_not_file_order():
    old = member("SYN-M-000001", cm="Old C.", lca="2026-12-01T10:00:00Z")
    new = member("SYN-M-000002", first="Bob", cm="New C.", lca="2026-12-01T05:30:00-05:00")  # 10:30Z
    for order in ((old, new), (new, old)):
        assert merge(*order).goldens[0].care_manager == "New C."


def test_offsets_compared_in_utc():
    # 09:00-06:00 = 15:00Z is newer than 14:00Z even though "09" < "14" as text.
    a = member("SYN-M-000001", cm="A", lca="2026-12-01T14:00:00Z")
    b = member("SYN-M-000002", first="Bob", cm="B", lca="2026-12-01T09:00:00-06:00")
    assert merge(a, b).goldens[0].care_manager == "B"


def test_do_not_contact_is_sticky_even_if_newer_record_says_otherwise():
    old_dnc = member("SYN-M-000001", dnc=True, lca="2026-01-01T00:00:00Z")
    newer = member("SYN-M-000002", first="Bob", dnc=False, lca="2026-12-01T00:00:00Z")
    g = merge(old_dnc, newer).goldens[0]
    assert g.contact_prefs.do_not_contact and g.suppressed


def test_tie_on_event_time_unions_gaps_and_flags_conflict():
    g = merge(member("SYN-M-000001", gaps=["GSD"], cm="A"),
              member("SYN-M-000002", first="Bob", gaps=["GSD", "EED"], cm="B")).goldens[0]
    assert g.open_gaps == ["EED", "GSD"]
    assert {"open_gaps_conflict_union_taken", "care_manager_conflict"} <= set(g.data_quality_flags)


def test_output_independent_of_input_order():
    recs = [version(member(f"SYN-M-00000{i}", first=f, cm=f"C{i}",
                           lca=f"2026-1{i % 2}-0{i}T00:00:00Z"))
            for i, f in enumerate(["Robert", "Bob", "Rob"], start=1)]
    recs.append(version(member("SYN-M-000009", last="Other")))
    outputs = {repr(ENGINE.merge("t", list(p))) for p in itertools.permutations(recs)}
    assert len(outputs) == 1


def test_transitive_chain_is_split():
    r = merge(member("SYN-M-000001", first="Alejandro"), member("SYN-M-000002", first="Alex"),
              member("SYN-M-000003", first="Alexander"))
    assert len(r.goldens) == 3
    assert any(x.reason == "transitive_chain_split" for x in r.reviews)
