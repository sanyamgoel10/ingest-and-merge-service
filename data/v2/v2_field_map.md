# Corvana member feed v2 (synthetic)
Every v2 record has `schema_version: 2` and `source_updated_at` (ISO-8601, offsets vary). v1 records have neither.

| v2 field | v1 equivalent |
|---|---|
| member_ref | member_id |
| given_name / family_name | first_name / last_name |
| sex | sex |
| birth_year | birth_year |
| lang | preferred_language |
| contact.phone | phone |
| assigned_cm | care_manager |
| risk.score | risk_score |
| gaps (array) | open_gaps |
| last_touch.at / last_touch.outcome | last_contact_at / last_contact_outcome |
| consent.outreach_status (`granted` / `revoked`) | the v1 consent flag (location changed) |
| deceased_on | deceased_date |

Pagination and rate limits are unchanged. v1 stops being delivered after the overlap ends.