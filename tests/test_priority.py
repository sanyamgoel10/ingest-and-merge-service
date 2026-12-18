from datetime import date

from app.domain.models import ClaimRecord, GoldenMember
from app.domain.priority import PriorityScorer

SCORER = PriorityScorer(date(2026, 12, 15))


def g(**kw) -> GoldenMember:
    base = dict(golden_id="gm_x", risk_score=1.0, open_gaps=["EED"],
                last_contact_at="2026-10-16T00:00:00+00:00", last_contact_outcome="voicemail",
                phone="3035550133")
    base.update(kw)
    return GoldenMember(**base)


def test_suppressed_and_no_gap_members_excluded():
    assert not SCORER.score(g(suppressed=True, suppression_reasons=["do_not_contact"])).eligible
    assert SCORER.score(g(open_gaps=[])).excluded_reason == "no_open_gaps"


def test_higher_risk_and_more_gaps_rank_higher():
    assert SCORER.score(g(risk_score=3.0)).score > SCORER.score(g()).score
    assert SCORER.score(g(open_gaps=["EED", "GSD"])).score > SCORER.score(g()).score


def test_never_contacted_beats_recently_reached():
    never = SCORER.score(g(last_contact_at=None, last_contact_outcome=None)).score
    reached = SCORER.score(g(last_contact_at="2026-12-10T00:00:00+00:00",
                             last_contact_outcome="reached")).score
    assert never > reached


def test_bad_phone_deprioritised_and_flagged():
    r = SCORER.score(g(phone=None))
    assert r.needs_contact_info and r.score < SCORER.score(g()).score


def test_recent_a1c_claim_does_not_close_gsd_but_stops_it_counting():
    claim = ClaimRecord("SYN-M-000001", "A1C-LAB", "2026-11-09", "2026-11-26")
    r = SCORER.score(g(open_gaps=["GSD"]), [claim])
    assert r.eligible and r.pending_claim_gaps == ("GSD",)
    assert r.score < SCORER.score(g(open_gaps=["GSD"])).score
