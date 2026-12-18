# Sunfield member ingest-and-merge service

Ingests Corvana member exports, merges duplicates into tenant-isolated golden
records, and serves them to care-management agents through a REST API.

- **Live:** https://sunfield-member-service.onrender.com (interactive docs at `/docs`).
  The free tier sleeps when idle, so the first request can take 30–60 s.
- **Data loaded:** the 5 provided files, auto-ingested on startup (idempotently).
  115 source rows → **112 golden members** (3 merged duplicate pairs), 12 suppressed, 4 claims.

## Run locally

```bash
python -m venv .venv
.venv/Scripts/pip install -r requirements-dev.txt        # Windows (bin/pip on macOS/Linux)
.venv/Scripts/python -m uvicorn app.main:create_app --factory --port 8000
.venv/Scripts/python -m pytest -q                        # 27 tests
```

Without `DATABASE_URL` it uses SQLite (`local.db`). Dev credentials: API key
`dev-sunfield-key` (tenant `sunfield`), `dev-other-key` (tenant `other-plan`),
admin `admin` / `dev-admin`. Docker: `docker build -t sunfield . && docker run -p 8000:8000 sunfield`.

| Env var | Purpose |
|---|---|
| `DATABASE_URL` | Postgres in production (Render injects it) |
| `API_KEYS` | `key1:tenant1,key2:tenant2`; the tenant comes only from the key |
| `ADMIN_USER` / `ADMIN_PASSWORD` | HTTP Basic for `/admin` and `/v1/admin/status` |
| `SEED_ON_STARTUP`, `SEED_DIR`, `SEED_TENANT` | Load the export files at boot (safe to repeat) |
| `AS_OF_DATE` | Date used for contact staleness (default `2026-12-15`) |

## API

All `/v1` calls need `X-API-Key` (or `Authorization: Bearer`).

| Method | Path | What it does |
|---|---|---|
| POST | `/v1/ingest/members`, `/v1/ingest/claims` | Body = one export page, as-is. Idempotent. |
| POST | `/v1/members/lookup` | `{member_id}` or `{golden_id}` → golden record + merge audit |
| GET | `/v1/members/{golden_id}` | Same; `golden_id` is an opaque hash, safe in URLs |
| POST | `/v1/members/search` | Filters: `care_manager`, `open_gap`, `name`, `needs_contact_info`, paging |
| GET | `/v1/worklist?care_manager=Dube N.` | Prioritised outreach list, with reasons per score |
| GET | `/v1/care-managers`, `/v1/review-queue` | Care manager list; possible duplicates not auto-merged |
| POST | `/v1/review-queue/{review_id}/resolve` | `same_person` or `different_people`; rebuilds immediately |
| GET | `/health`, `/ready`, `/metrics` | Liveness; readiness (DB up and data loaded); Prometheus text |
| GET | `/admin` | Minimal status page (counts, last ingest), HTTP Basic |

Member identifiers and names only travel in POST bodies, never URLs.

## Design

```
app/
  core/         settings, JSON logging, metrics
  domain/       pure logic, no I/O: models, validation, matching, survivorship, merge, priority
  persistence/  schema, tenant-scoped repositories, unit of work
  services/     ingestion (one FeedHandler per feed), golden rebuild, queries, status, seeding
  api/          routers, schemas, auth dependencies, access-log middleware
  container.py  composition root (only place concrete classes are wired)
```

**Idempotency (three layers).** (1) Each page has a content hash; a replayed page is a
no-op. (2) Each record has a content hash with `UNIQUE(tenant, content_hash)`, so a record
re-sent in a nightly full dump or an overlapping page is skipped. (3) Golden records are a
pure function of the *set* of stored source records, rebuilt in the same transaction, so
arrival order and replays cannot change results (tested by permuting inputs).

**Matching.** Records auto-merge only when last name, birth year, sex, a nickname-compatible
first name (Jon/Jonathan, Alex/Alejandro, Lupe/Guadalupe…) **and** a valid shared phone all
agree. The same match without a shared phone goes to a review queue and is *not* merged.
Clusters that chain incompatible names (Alejandro~Alex~Alexander) are split and queued.
Why so conservative: a false merge shows one person's PHI on another's record; a missed merge
is recoverable.

**Survivorship.** Per field, the newest non-null value by event time (`last_contact_at`,
normalized to UTC) wins, not file order. A record with no logged contact has no event time and
sorts oldest. Ties: later snapshot, then higher member_id (stable). If tied versions disagree
on `open_gaps` we take the union (never silently drop an open gap) and flag it; care manager
disagreements are flagged too. **`do_not_contact` and `deceased_date` are sticky:** if any
source says so, the golden record does, whatever a newer record says (Andre's rule, owned by Mei).

**Worklist priority** (`app/domain/priority.py`): risk score + 0.75 per open gap + staleness
(never contacted +1.0, else days since contact / 60, capped at 1) − 1.0 if reached in the last
14 days − 1.0 if there's no usable phone or the last outcome was `wrong_number`. Do-not-contact,
deceased and no-gap members are excluded. Every item carries its reasons.

**Tenant isolation.** The tenant comes only from the API key. Repositories are constructed for
one tenant and add the filter to every statement themselves, and all unique keys are per tenant.
Tested by loading the same `member_id` into two tenants.

**PHI.** Logs are JSON with a whitelist of fields (counts, ids of batches, route templates); a
test asserts no member id, name or phone appears. Do-not-contact/deceased members are returned
only as a stub (`suppressed: true`, no contact details) and never appear in search or worklists.

**Store and auth choices.** Postgres (Render) for unique constraints, transactions and
per-tenant advisory locks; SQLite for local dev and tests. Static API keys mapped to tenants
via env; HTTP Basic for the admin view. Simple, and enough for a sandbox.

## Assumptions (and who would confirm them)

- Tenant = the plan; one key per tenant (Andre). The exports carry no tenant field.
- `birth_year` + sex + last name + compatible first name + shared phone is strong enough to
  auto-merge; DOB/sex assumed mostly clean (Andre — he could not vouch for field quality).
- Gap status is Corvana's, carried as-is; we don't re-derive HEDIS (Andre).
- An `A1C-LAB` claim received after the snapshot *may* close GSD: we keep the gap open but stop
  it adding priority and show "verify before outreach" (Andre / quality team).
- `do_not_contact` covers all outreach and is sticky across merges (Andre; Mei owns changes).
- Timestamps without an offset would be treated as UTC and flagged (none in this data).
- "As of" for staleness is the brief's snapshot date 2026-12-15 (files say 2026-12-09).

## Data issues found and how they were handled

| Issue | Handling |
|---|---|
| `member_id` not unique per person: 3 nickname pairs (Jon/Jonathan, Alex/Alejandro, Lupe/Guadalupe) | Merged by the matching rule; audit entry per merge |
| All 3 pairs tie exactly on `last_contact_at`; they disagree on care manager (2) and open gaps (1) | Deterministic tie-break; gaps unioned; conflicts flagged on the record |
| No DOB or address, only `birth_year` | Conservative rule; weaker matches go to review |
| 30 phone numbers shared by different people (households) | Phone is only a supporting signal, never enough on its own |
| 5 junk phones (`""`, `N/A`, `000-000-0000`, `5550100`, `(303) 555-01`) | Set to null, flagged `invalid_phone`, worklist marks `needs_contact_info` |
| Mixed timestamps: 70 `Z`, 11 `-05:00`, 12 `-06:00`, 22 null | All compared in UTC; null = no event time |
| `open_gaps` in inconsistent order | Sorted and de-duplicated, unknown codes dropped + flagged |
| No tenant field | Tenant derived from API key |
| Files' `snapshot_date` (12-09) ≠ brief (12-15) | Brief's date used for staleness; source snapshot kept per record |
| 13 do-not-contact source records (12 golden after merge) | Suppressed everywhere |
| 26 `wrong_number` last outcomes | Deprioritised and flagged |
| Claims feed is "informational"; 2 A1C labs for members with open GSD; 1 claim for a do-not-contact member | Linked to golden via member_id; hint only, never closes a gap; suppressed member stays suppressed |
| No invalid rows in this data | Quarantine path still built and tested (bad birth year, missing consent, etc.) |

## What I cut

- Outcomes write-back (`POST /v1/outcomes` in the metadata). No reviewer identity/audit on review decisions.
- Incremental merge: every ingest rebuilds the tenant's golden set. Fine for 115 rows; see the
  architecture note for 5M.
- Golden IDs are a hash of the cluster's smallest member_id, so they can change if a cluster
  gains a smaller id. Lookup by any source member_id always works.
- Name/gap search filters run in Python, not SQL. No cursor pagination.
- `create_all` instead of migrations (Alembic); API keys in env, not hashed in a table; no rate limiting.
- Single web instance; the in-process lock plus Postgres advisory lock serialize writes per tenant.

## Corvana feed v2 cutover

Both formats are ingested side by side, even mixed in one page (`data` or `records`
envelope; each row routed by its own `schema_version`). `MemberV2Adapter` maps v2 fields onto
the v1 shape so both pass the same validation rules; `consent.outreach_status` maps to
`do_not_contact` (`revoked` = true; anything else quarantines).

- **Event time:** v2 uses `source_updated_at`; v1 has none, so it counts as its snapshot
  (2026-12-09) (Andre). Newer value wins per field; `field_sources` on each golden record shows
  which source and schema version supplied every field.
- **Consent:** most restrictive always wins. Any v1 opt-out or v2 `revoked` makes the member
  do-not-contact; a later `granted` does not undo it (Mei's rule).
- **Reused IDs:** all 5 overlapping v2 `member_ref`s belong to different people than the v1
  `member_id` (name, sex and birth year differ). They are not merged: the v2 person gets its own
  golden record (source key `<id>@v2`), the pair goes to the review queue, and if the v2 person is
  revoked or deceased the v1 member is held from outreach (`identity_conflict_hold`).
- **Review queue:** `GET /v1/review-queue` lists pending items by opaque `review_id` and
  golden ids, plus `holding_from_outreach` (held, never silently dropped; also counted as
  `held_for_identity_review` on the admin status). `POST /v1/review-queue/{review_id}/resolve`
  with `same_person` (merge; strictest consent applies) or `different_people` (keep apart, lift
  the hold). Decisions are stored and survive every rebuild and replay. Owner: Andre's data
  stewardship team.
- **Result on the provided data:** 110 of 112 existing golden records unchanged; 2 held; 6 new.
- **Rollback:** set `MEMBER_V2_ENABLED=false` and restart. v2 rows are quarantined, stored v2
  rows are excluded from the rebuild, and golden records return to exactly the v1 result
  (tested). Flipping it back restores v2 with no re-delivery.

## Architecture note: scaling to 5M records per tenant

**Ingest becomes asynchronous.** `POST /ingest` only checks the page hash, writes the raw page to
object storage and enqueues a message (SQS or Kafka, partitioned by tenant), returning `202`.
Workers do validation, storage and merging.

**Backpressure.** Each tenant has a bounded queue. When its lag passes a threshold, ingest returns
`429` with `Retry-After` (the same contract Corvana already uses). Workers pull with a fixed
concurrency per tenant, so one large tenant cannot starve others.

**Retries.** Delivery is at-least-once, which is safe because every write is idempotent by
content hash. Transient failures retry with exponential backoff and jitter, up to 5 attempts.

**Dead-lettering.** Pages that still fail go to a DLQ with the error, and the admin view shows
DLQ depth. Bad *records* never block a page: they go to the quarantine table with reason codes,
and a replay tool re-drives either after a fix.

**Incremental merge.** Full rebuilds don't scale. Merging is already local to a blocking key
(last name, birth year, sex), so a worker marks only the touched blocks dirty and recomputes those.
A block is a handful of rows, so cost tracks the change, not the tenant size. Golden rows are
upserted, and golden IDs become stable surrogate keys with a redirect table when clusters change.

**Store.** Postgres stays: partitions per tenant, indexes on (tenant, care_manager, score),
read replicas for the API, and the worklist precomputed per care manager.

**What Postgres gives up.** Writes scale only vertically on one primary, so very large or many
tenants eventually need sharding (Citus or a database per tenant). JSON read models are poor for
analytics, which belong in a warehouse. And reads become eventually consistent: the worklist lags
ingest by the queue delay, which we expose as "last rebuilt at".
