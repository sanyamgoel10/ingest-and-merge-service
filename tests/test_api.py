import json
import logging

from app.core.logging import JsonFormatter
from app.persistence import tables
from tests.conftest import DATA_DIR
from tests.helpers import member, page

SUN = {"x-api-key": "k-sun"}
OTHER = {"x-api-key": "k-other"}
ADMIN = ("admin", "dev-admin")


def golden_snapshot(container):
    with container.db.engine.connect() as conn:
        return sorted(json.dumps(r.data, sort_keys=True)
                      for r in conn.execute(tables.golden_members.select()))


def counts(client):
    s = client.get("/v1/admin/status", auth=ADMIN).json()["sunfield"]
    return {k: v for k, v in s.items() if not k.startswith("last_")}


def test_real_files_load_and_replay_is_a_noop(client, container):
    container.seeder.seed("sunfield", DATA_DIR)
    before, stats = golden_snapshot(container), counts(client)
    replay = container.seeder.seed("sunfield", DATA_DIR)
    assert all(r.status == "duplicate_batch" for r in replay)
    assert golden_snapshot(container) == before and counts(client) == stats
    # v1: 115 rows, 3 nickname pairs merged -> 112. v2: 8 rows, 1 exact duplicate -> 7 new;
    # 5 reuse a v1 id for a different person + 1 new member -> 6 new goldens.
    assert stats["source_records"] == 122 and stats["golden_members"] == 118
    assert stats["merged_clusters"] == 3 and stats["review_queue"] == 5


def test_overlapping_page_does_not_double_count(client):
    r1 = client.post("/v1/ingest/members", json=page([member("SYN-M-000001")]), headers=SUN).json()
    r2 = client.post("/v1/ingest/members", headers=SUN, json=page(
        [member("SYN-M-000001"), member("SYN-M-000002", last="Zed")], snapshot="2026-12-10")).json()
    assert r1["new"] == 1 and r2["new"] == 1 and r2["duplicates"] == 1


def test_out_of_order_pages_converge(client):
    older = page([member("SYN-M-000001", cm="Old C.", lca="2026-11-01T00:00:00Z")])
    newer = page([member("SYN-M-000001", cm="New C.", lca="2026-12-01T00:00:00Z")], "2026-12-12")
    client.post("/v1/ingest/members", json=newer, headers=SUN)
    client.post("/v1/ingest/members", json=older, headers=SUN)  # arrives late
    r = client.post("/v1/members/lookup", json={"member_id": "SYN-M-000001"}, headers=SUN).json()
    assert r["care_manager"] == "New C."


def test_tenant_isolation(client):
    client.post("/v1/ingest/members", json=page([member("SYN-M-000001")]), headers=SUN)
    client.post("/v1/ingest/members", json=page([member("SYN-M-000001", first="Other")]), headers=OTHER)
    a = client.post("/v1/members/lookup", json={"member_id": "SYN-M-000001"}, headers=SUN).json()
    b = client.post("/v1/members/lookup", json={"member_id": "SYN-M-000001"}, headers=OTHER).json()
    assert a["first_name"] == "Robert" and b["first_name"] == "Other"
    assert client.get(f"/v1/members/{a['golden_id']}", headers=OTHER).status_code == 404
    wl = client.get("/v1/worklist", params={"care_manager": "Dube N."}, headers=OTHER).json()
    assert [i["golden_id"] for i in wl["items"]] == [b["golden_id"]]
    assert client.get("/v1/worklist", params={"care_manager": "Dube N."}).status_code == 401


def test_dnc_never_in_worklist_or_search_and_lookup_is_stub(client):
    client.post("/v1/ingest/members", headers=SUN, json=page(
        [member("SYN-M-000001", dnc=True), member("SYN-M-000002", last="Ok")]))
    wl = client.get("/v1/worklist", params={"care_manager": "Dube N."}, headers=SUN).json()
    s = client.post("/v1/members/search", json={"care_manager": "Dube N."}, headers=SUN).json()
    assert wl["count"] == 1 and s["total"] == 1
    stub = client.post("/v1/members/lookup", json={"member_id": "SYN-M-000001"}, headers=SUN).json()
    assert stub == {"golden_id": stub["golden_id"], "suppressed": True,
                    "suppression_reasons": ["do_not_contact"], "contactable": False}


def test_bad_records_quarantined_rest_loads(client):
    bad = member("SYN-M-000003")
    bad["birth_year"] = "unknown"
    bad2 = member("SYN-M-000004")
    bad2["contact_prefs"] = None
    r = client.post("/v1/ingest/members", json=page([member("SYN-M-000001"), bad, bad2]),
                    headers=SUN).json()
    assert r["new"] == 1 and r["quarantined"] == 2
    reasons = client.get("/v1/admin/status", auth=ADMIN).json()["sunfield"]["quarantine_reasons"]
    assert reasons == {"invalid_birth_year": 1, "invalid_contact_prefs": 1}


def test_worklist_is_sorted_by_score(client, container):
    container.seeder.seed("sunfield", DATA_DIR)
    wl = client.get("/v1/worklist", params={"care_manager": "Engström K."}, headers=SUN).json()
    scores = [i["score"] for i in wl["items"]]
    assert scores and scores == sorted(scores, reverse=True)


def test_logs_contain_no_member_data(client, container, caplog):
    caplog.set_level(logging.INFO)
    container.seeder.seed("sunfield", DATA_DIR)
    client.post("/v1/members/lookup", json={"member_id": "SYN-M-449794"}, headers=SUN)
    client.post("/v1/members/search", json={"name": "Huang"}, headers=SUN)
    out = "\n".join(JsonFormatter().format(r) for r in caplog.records)
    assert "batch_ingested" in out
    for needle in ["SYN-M-", "Huang", "Darnell", "555-01"]:
        assert needle not in out


def test_root_shows_starting_page_until_data_is_loaded(tmp_path):
    from fastapi.testclient import TestClient
    from app.core.config import Settings
    from app.main import create_app
    app = create_app(Settings(database_url=f"sqlite:///{tmp_path}/r.db", seed_on_startup=True,
                              seed_dir=str(tmp_path)))  # empty dir -> nothing loads
    with TestClient(app) as c:
        r = c.get("/", follow_redirects=False)
        assert r.status_code == 503 and "starting up" in r.text
        assert 'http-equiv="refresh"' in r.text
        assert c.get("/ready").status_code == 503


def test_health_ready_admin(client):
    root = client.get("/", follow_redirects=False)
    assert root.status_code == 307 and root.headers["location"] == "/docs"
    assert client.get("/health").json() == {"status": "ok"}
    assert client.get("/ready").status_code == 200
    assert client.get("/admin").status_code == 401
    assert client.get("/admin", auth=ADMIN).status_code == 200


def test_docs_offer_api_key_authorize_on_tenant_routes(client):
    spec = client.get("/openapi.json").json()
    assert spec["components"]["securitySchemes"]["APIKeyHeader"]["name"] == "x-api-key"
    for path, methods in spec["paths"].items():
        if path.startswith("/v1/") and not path.startswith("/v1/admin"):
            assert all(op["security"] == [{"APIKeyHeader": []}] for op in methods.values()), path


def test_key_accepted_as_header_or_bearer_and_rejected_otherwise(client):
    url = "/v1/care-managers"
    assert client.get(url, headers={"x-api-key": "k-sun"}).status_code == 200
    assert client.get(url, headers={"Authorization": "Bearer k-sun"}).status_code == 200
    assert client.get(url).status_code == 401
    assert client.get(url, headers={"x-api-key": "wrong"}).status_code == 401
