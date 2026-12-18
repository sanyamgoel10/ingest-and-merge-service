"""Corvana member feed v2 cutover: both formats, no regressions, rollback."""

from fastapi.testclient import TestClient

from app.core.config import Settings
from app.domain.validation import MemberValidator
from app.domain.validation_v2 import MemberV2Validator
from app.main import create_app
from tests.conftest import DATA_DIR
from tests.helpers import member, page

SUN = {"x-api-key": "k-sun"}
V2 = MemberV2Validator(MemberValidator(2026))


def v2(ref, given="Robert", family="Smith", by=1970, sex="M", phone="503-555-0142",
       status="granted", updated="2026-12-16T09:00:00Z", gaps=("EED",), deceased=None):
    return {"schema_version": 2, "member_ref": ref, "given_name": given, "family_name": family,
            "sex": sex, "birth_year": by, "lang": "en", "contact": {"phone": phone},
            "assigned_cm": "Dube N.", "risk": {"score": 1.5}, "gaps": list(gaps),
            "last_touch": {"at": None, "outcome": "left_voicemail"},
            "consent": {"outreach_status": status}, "deceased_on": deceased,
            "source_updated_at": updated}


def delivery(*records):
    return {"schema_version": 2, "records": list(records)}


def test_v2_fields_map_onto_the_same_record_shape():
    r = V2.validate(v2("SYN-M-000001", status="revoked")).value
    assert (r.first_name, r.phone, r.schema_version) == ("Robert", "5035550142", 2)
    assert r.contact_prefs.do_not_contact is True and r.contact_prefs.sms is None
    assert r.last_contact_outcome == "voicemail"
    assert r.source_updated_at == "2026-12-16T09:00:00+00:00"


def test_v2_without_consent_or_timestamp_is_quarantined():
    bad = v2("SYN-M-000001")
    bad["consent"] = {"outreach_status": "maybe"}
    assert "invalid_contact_prefs" in V2.validate(bad).reasons
    bad = v2("SYN-M-000001", updated=None)
    assert "missing_or_invalid_source_updated_at" in V2.validate(bad).reasons


def test_v2_update_for_same_person_wins_by_source_updated_at(client):
    client.post("/v1/ingest/members", headers=SUN, json=page([member("SYN-M-000001", cm="Old C.")]))
    client.post("/v1/ingest/members", headers=SUN, json=delivery(v2("SYN-M-000001", gaps=["GSD"])))
    g = client.post("/v1/members/lookup", json={"member_id": "SYN-M-000001"}, headers=SUN).json()
    assert g["open_gaps"] == ["GSD"] and g["care_manager"] == "Dube N."
    assert g["field_sources"]["open_gaps"] == {"source": "SYN-M-000001", "schema_version": 2}


def test_v2_revocation_is_sticky_and_most_restrictive_wins(client):
    client.post("/v1/ingest/members", headers=SUN, json=page([member("SYN-M-000001")]))
    client.post("/v1/ingest/members", headers=SUN, json=delivery(v2("SYN-M-000001", status="revoked")))
    # a later v2 'granted' does not undo the revocation
    client.post("/v1/ingest/members", headers=SUN,
                json=delivery(v2("SYN-M-000001", updated="2026-12-17T09:00:00Z")))
    g = client.post("/v1/members/lookup", json={"member_id": "SYN-M-000001"}, headers=SUN).json()
    assert g["suppressed"] and g["suppression_reasons"] == ["do_not_contact"]


def test_offsets_in_source_updated_at_order_correctly(client):
    # 22:00-08:00 on the 15th is 06:00Z on the 16th: older than 08:00Z.
    client.post("/v1/ingest/members", headers=SUN, json=delivery(
        v2("SYN-M-000001", gaps=["BCS-E", "GSD"], updated="2026-12-16T08:00:00Z"),
        v2("SYN-M-000001", gaps=["BCS-E", "EED", "GSD"], updated="2026-12-15T22:00:00-08:00")))
    g = client.post("/v1/members/lookup", json={"member_id": "SYN-M-000001"}, headers=SUN).json()
    assert g["open_gaps"] == ["BCS-E", "GSD"]


def test_reused_id_for_a_different_person_is_not_merged_and_holds_outreach(client):
    client.post("/v1/ingest/members", headers=SUN, json=page([member("SYN-M-000001")]))
    client.post("/v1/ingest/members", headers=SUN, json=delivery(
        v2("SYN-M-000001", given="Tomas", family="Okafor", by=1958, status="revoked")))
    original = client.post("/v1/members/lookup", json={"member_id": "SYN-M-000001"}, headers=SUN).json()
    assert original["suppression_reasons"] == ["identity_conflict_hold"]
    review = client.get("/v1/review-queue", headers=SUN).json()["items"]
    assert [r["reason"] for r in review] == ["same_id_different_identity"]
    assert review[0]["golden_a"] != review[0]["golden_b"]


def test_v2_replay_is_a_noop(client):
    body = delivery(v2("SYN-M-000001"), v2("SYN-M-000001"))  # exact duplicate row too
    first = client.post("/v1/ingest/members", headers=SUN, json=body).json()
    assert first["new"] == 1 and first["duplicates"] == 1
    assert client.post("/v1/ingest/members", headers=SUN, json=body).json()["status"] == "duplicate_batch"


def test_rollback_flag_restores_v1_only_golden_records(tmp_path):
    db = f"sqlite:///{tmp_path}/rb.db"

    def goldens(enabled):
        app = create_app(Settings(database_url=db, seed_on_startup=True, member_v2_enabled=enabled,
                                  api_keys={"k-sun": "sunfield"}))
        with TestClient(app) as c:
            return c.get("/v1/admin/status", auth=("admin", "dev-admin")).json()["sunfield"]

    on = goldens(True)
    off = goldens(False)          # same database, flag off, restart
    back_on = goldens(True)
    assert on["golden_members"] == 118 and off["golden_members"] == 112
    assert off["suppressed_members"] == 12 and back_on == {**on, "last_ingest_at": back_on["last_ingest_at"],
                                                           "last_rebuild_at": back_on["last_rebuild_at"]}


def _reused_id_setup(client):
    client.post("/v1/ingest/members", headers=SUN, json=page([member("SYN-M-000001")]))
    client.post("/v1/ingest/members", headers=SUN, json=delivery(
        v2("SYN-M-000001", given="Tomas", family="Okafor", by=1958, status="revoked")))
    [item] = client.get("/v1/review-queue", headers=SUN).json()["items"]
    return item


def _lookup(client):
    return client.post("/v1/members/lookup", json={"member_id": "SYN-M-000001"}, headers=SUN).json()


def test_queue_shows_who_is_held_so_nobody_is_silently_dropped(client):
    item = _reused_id_setup(client)
    assert item["holding_from_outreach"] == [_lookup(client)["golden_id"]]
    status = client.get("/v1/admin/status", auth=("admin", "dev-admin")).json()["sunfield"]
    assert status["held_for_identity_review"] == 1


def test_resolve_different_people_lifts_the_hold(client):
    item = _reused_id_setup(client)
    r = client.post(f"/v1/review-queue/{item['review_id']}/resolve", headers=SUN,
                    json={"decision": "different_people"})
    assert r.status_code == 200
    assert _lookup(client)["contactable"] is True
    assert client.get("/v1/review-queue", headers=SUN).json()["items"] == []


def test_resolve_same_person_merges_and_strictest_consent_wins(client):
    item = _reused_id_setup(client)
    client.post(f"/v1/review-queue/{item['review_id']}/resolve", headers=SUN,
                json={"decision": "same_person"})
    g = _lookup(client)
    assert g["suppression_reasons"] == ["do_not_contact"]  # v2 'revoked' now applies


def test_decision_survives_replay_and_rebuild(client):
    item = _reused_id_setup(client)
    client.post(f"/v1/review-queue/{item['review_id']}/resolve", headers=SUN,
                json={"decision": "different_people"})
    client.post("/v1/ingest/members", headers=SUN, json=page([member("SYN-M-000002", last="New")]))
    assert _lookup(client)["contactable"] is True


def test_resolve_is_tenant_scoped_validated_and_logs_no_member_data(client, caplog):
    import logging
    from app.core.logging import JsonFormatter
    caplog.set_level(logging.INFO)
    item = _reused_id_setup(client)
    url = f"/v1/review-queue/{item['review_id']}/resolve"
    assert "SYN-M-" not in url and item["review_id"].startswith("rv_")
    assert client.post(url, headers={"x-api-key": "k-other"},
                       json={"decision": "same_person"}).status_code == 404
    assert client.post(url, headers=SUN, json={"decision": "maybe"}).status_code == 422
    client.post(url, headers=SUN, json={"decision": "different_people"})
    out = "\n".join(JsonFormatter().format(r) for r in caplog.records)
    assert "review_resolved" in out
    for needle in ["SYN-M-", "Okafor", "Tomas", "Smith"]:
        assert needle not in out
