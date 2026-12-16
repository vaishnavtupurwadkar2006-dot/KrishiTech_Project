# KrishiTech — API Specification

Status: Phase 1 contract, **revision 2 (8 Dec 2026)** — awaiting approval. The FastAPI implementation will publish the exact OpenAPI document at `/api/v1/openapi.json`; this file is the agreed contract it must match.

---

## 1. Conventions

| Topic | Rule |
|---|---|
| Base path | `/api/v1` (browser reaches it through the Next.js `/api/*` proxy). **Every path in the tables below is relative to `/api/v1`** — `/health` means `/api/v1/health`. There are no un-prefixed routes: health, webhooks, device ingest and job endpoints all live under `/api/v1` (full paths listed in §16) |
| Format | JSON, UTF-8. Dates `YYYY-MM-DD` (IST); timestamps ISO 8601 with offset |
| Auth | Session cookie `kt_session`; non-GET requests also send `X-CSRF-Token` |
| Roles | `F` farmer · `B` buyer (verified) · `Bu` buyer (any status) · `A` admin · `P` public · `S` system (job secret / device token / Meta signature) |
| Ownership | Enforced in services: a farmer only sees their own farms/cycles; a buyer only their requirements/offers/orders; shared data passes through visibility rules |
| Pagination | `?page=1&page_size=20` (max 100). Response `{ "items": [...], "page": 1, "page_size": 20, "total": 134 }`. High-volume series (prices, sensor readings) use date ranges instead and are capped at 2,000 points with server-side down-sampling. |
| Sorting / filtering | `?sort=-created_at`; whitelisted filter fields per endpoint |
| Money and quantities | Objects: `{ "amount": "2450.00", "currency": "INR" }`, `{ "value": "12.500", "unit": "QUINTAL" }` — decimals as strings |
| Data honesty fields | Any externally sourced or simulated data includes `source`, `as_of` / `reported_date`, `retrieved_at`, `is_simulated`, `is_stale` |
| Idempotency | `Idempotency-Key` header accepted on create-offer, counter-offer, accept, record-harvest-event, allocate (24 h) |
| IDs | UUIDv4 strings for user-facing records; integers for reference data and high-volume rows |
| Errors | `{ "error": { "code": "offer_not_pending", "message": "This offer was already answered.", "details": {...}, "request_id": "…" } }` |
| Status codes | 200, 201, 204; 400 validation, 401 unauthenticated, 403 forbidden (role/ownership), 404 not found (also used for other users' records), 409 state conflict, 413 too large, 422 schema, 429 rate limit, 503 provider unavailable |
| Versioning | Breaking changes → `/api/v2`; additive changes allowed in v1 |

---

## 2. Auth and accounts

| Method | Path | Role | Purpose |
|---|---|---|---|
| POST | `/auth/register/farmer` | P | Create farmer (name, phone, password, optional email, district, language) |
| POST | `/auth/register/buyer` | P | Create buyer user + business profile (`verification_status = unsubmitted`; `pending` once documents are submitted; can browse but not contact farmers until `verified`) |
| POST | `/auth/login` | P | Email or phone + password → sets session + CSRF cookies |
| POST | `/auth/logout` | any | Revoke current session |
| GET | `/auth/me` | any | User, role, profile summary, verification status, WhatsApp link status |
| POST | `/auth/password` | any | Change password while signed in (current password required; revokes other sessions) |
| POST | `/auth/password/forgot` | P | `{identifier}` (email or phone) → **always** 202 `{"status":"if_account_exists_instructions_sent"}`; never reveals whether an account exists |
| POST | `/auth/password/reset/verify` | P | `{token}` or `{phone, code}` → 200 `{valid:true, expires_at}` or 400 `reset_token_invalid` (counts an attempt) |
| POST | `/auth/password/reset` | P | `{token or phone+code, new_password}` → sets password, marks token used, revokes **all** sessions, audit entry, confirmation notification → 204 |
| GET | `/auth/sessions` · DELETE `/auth/sessions/{id}` | any | List / revoke own sessions |
| POST | `/auth/invites/{token}/accept` | P | Accept admin invite (sets name + password) |
| GET | `/ref/public/states` · `/ref/public/districts?state=` | P | Active states and their districts, for the public registration forms |
| GET/PATCH | `/me/profile` | F, Bu | Farmer profile or buyer business profile |
| PATCH | `/me/preferences` | any | Language, notification channels |

Public registration never accepts a `role` field.

### Forgotten password (full flow in [docs/WORKFLOWS.md](docs/WORKFLOWS.md#5-forgotten-password-and-reset))
| Step | Behaviour |
|---|---|
| Channel choice | Identifier is an email with a verified address → **email link** (30 min). Phone with a linked, opted-in WhatsApp number → **6-digit WhatsApp code** (10 min). Neither → no message; the generic 202 still returns and the page tells the user to contact an admin |
| Admin route | `POST /admin/users/{id}/password-reset-link` → one-time link valid 24 h, shown once to the admin to pass on in person/phone; audited |
| Token storage | Only a SHA-256 hash in `password_reset_token`; a new request revokes older unused tokens |
| Limits | 3 requests per identifier per hour, 10 per IP per hour, 5 wrong codes then the token is locked |
| After reset | Password policy re-checked (minimum 8 characters, breached-password list check — same rule as registration), all sessions revoked, user signs in again |
| Dependencies | Email needs an SMTP provider (`SMTP_*` settings — provider chosen and tested in Phase 2/8; until then `EMAIL_MODE=console` logs links in development only). WhatsApp codes need an approved **authentication** template (Phase 8). Until a channel is configured, the admin route is the working fallback |

## 3. Buyer verification

| Method | Path | Role | Purpose |
|---|---|---|---|
| POST | `/buyer/verification` | Bu | Submit request with document `media_asset` IDs |
| GET | `/buyer/verification` | Bu | Current status, reviewer notes |
| GET | `/admin/verifications?status=pending` | A | Queue |
| GET | `/admin/verifications/{id}` | A | Detail with presigned document links |
| POST | `/admin/verifications/{id}/decision` | A | `approve` · `reject` · `needs_info` + notes (audited, notifies buyer) |

## 4. Media

| Method | Path | Role | Purpose |
|---|---|---|---|
| POST | `/media/upload-url` | F, Bu, A | `{purpose, content_type, size_bytes}` → `{media_id, upload_url, expires_at}` |
| POST | `/media/{id}/complete` | owner | Verify object, strip EXIF, make variants |
| GET | `/media/{id}` | owner / permitted | Metadata + short-lived view URLs |
| DELETE | `/media/{id}` | owner | Soft delete if not referenced |

## 5. Reference data

| Method | Path | Role | Purpose |
|---|---|---|---|
| GET | `/ref/states` · `/ref/districts?state=` · `/ref/markets?district=&state=&q=` | any | Geography |
| GET | `/ref/crops` · `/ref/crops/{id}` (varieties, calendars, linked commodities) | any | Catalogue |
| GET | `/ref/units?kind=` | any | Units |
| GET | `/ref/commodities?q=` | any | Market commodities |
| POST/PATCH | `/admin/crops` · `/admin/crops/{id}` · `/admin/crops/{id}/varieties` | A | Manage catalogue (no code change needed). `PATCH /admin/crops/{id}` sets `default_lifecycle_type`, `allowed_lifecycle_types`, `lifecycle_note` (422 `lifecycle_default_not_allowed` if the default is not allowed); applies to new crop cycles only; audited |
| POST/PATCH | `/admin/calendars` · `/admin/calendars/{id}` (+ stages, activities) | A | Cited crop calendars, versioned |
| POST/PATCH | `/admin/commodities`, `/admin/crop-commodity-links` | A | Commodity list and crop links |
| GET/PATCH | `/admin/aliases/{markets|commodities|units}` | A | Review and confirm raw names/units from imports |
| POST/PATCH | `/admin/markets` | A | Markets and coordinates |
| POST/PATCH | `/admin/advisory-rules` | A | Crop-stage advisory rules with sources |

## 6. Farms and plots (farmer)

| Method | Path | Role | Purpose |
|---|---|---|---|
| GET/POST | `/farms` | F | List / create farm |
| GET/PATCH | `/farms/{id}` · POST `/farms/{id}/archive` | F (owner) | Detail (with plots and active cycles) / edit / archive |
| GET/POST | `/farms/{id}/plots` | F | List / create plot |
| GET/PATCH | `/plots/{id}` · POST `/plots/{id}/archive` | F | Detail (cycles history, sensors, weather) / edit / archive |

## 7. Crop lifecycle

| Method | Path | Role | Purpose |
|---|---|---|---|
| GET | `/crop-cycles?status=&crop=&farm=` | F | My cycles |
| POST | `/crop-cycles` | F | Create (plot, crop, variety, sowing/planting date + precision, area, plant count, method, expected duration/production) + optional `lifecycle_type` (one of the crop's `allowed_lifecycle_types`; default the crop's `default_lifecycle_type`) and `lifecycle_note` → 422 `lifecycle_not_allowed` otherwise; generates calendar tasks + first harvest estimate (perennials: for `current_season_label`) |
| GET | `/crop-cycles/{id}` | F | Detail: lifecycle type, timeline, reported vs estimated stage, current estimate, tasks, updates, harvest events with their lots, availability, orders |
| PATCH | `/crop-cycles/{id}` | F | Edit allowed fields (history-relevant fields audited) |
| POST | `/crop-cycles/{id}/status` | F | Explicit transitions only: `active`, `abandoned`, `close` (annual multi-harvest → `completed`), `retire` (perennial → `retired`), `start_season` (perennial: sets `current_season_label`). Harvest-driven transitions happen only through harvest events. Disallowed transition → 409 `invalid_cycle_transition` |
| GET/POST | `/crop-cycles/{id}/updates` | F | Progress history / add update (stage, notes, observations, `photo_media_ids`) |
| POST | `/crop-cycles/{id}/updates/{uid}/correction` | F | Correction as a new linked update |
| GET | `/crop-cycles/{id}/harvest-estimates` | F | Estimate history |
| POST | `/crop-cycles/{id}/harvest-estimates` | F | Farmer-entered estimate (window, quantity range) |
| GET | `/crop-cycles/{id}/harvest-events` | F | Harvest events in sequence, each with its lots and allocation totals |
| POST | `/crop-cycles/{id}/harvest-events` | F | **Record a harvest event**: `harvest_date`, optional `harvest_end_date`, `season_label` (perennial: required), `is_final_harvest` (ignored/forced for single-harvest and perennial), `lots:[{quantity, unit, grade, variety_text, storage_location, photo_media_ids}]` (≥1; units must be confirmed and of one kind — 422 `incompatible_units` / `unit_not_confirmed`; totals are returned in base and display units) → 201 with event + lots + resulting cycle status. **Does not change any order status**; buyers with open orders on the cycle are notified |
| GET | `/harvest-events/{id}` | F | Event detail |
| POST | `/harvest-events/{id}/void` | F | `{reason}` → allowed only while none of its lots is allocated (else 409 `harvest_event_has_allocations`) |
| GET | `/tasks?status=&due_before=&cycle=` | F | Tasks with derived `is_overdue` |
| POST | `/tasks` | F | Farmer-created task |
| PATCH | `/tasks/{id}` | F | Edit / `done` / `skipped` / snooze |
| GET | `/dashboard/farmer` | F | Aggregated home: today's tasks, active cycles with stage, alerts, price snapshot for my crops, new offers, weather summary |

## 8. Procurement

### Availability (farmer side)
| Method | Path | Role | Purpose |
|---|---|---|---|
| POST | `/crop-cycles/{id}/availability` | F | Create draft from cycle (window, quantity estimate, grade, asking price, visibility; perennials: `season_label`) |
| PATCH | `/availability/{id}` | F | Edit; `status`: `published` · `paused` · `closed` |
| POST | `/availability/{id}/confirm` | F | "Still accurate" — refreshes `last_confirmed_at` |
| GET | `/availability/mine` | F | My published supply |

### Requirements (buyer side)
| Method | Path | Role | Purpose |
|---|---|---|---|
| GET/POST | `/requirements` | Bu (create drafts) / B (open) | List mine / create |
| GET/PATCH | `/requirements/{id}` | owner | Detail / edit / status |
| GET | `/requirements/{id}/matches` | B | Ranked matches with factor breakdown |

### Discovery and matching
| Method | Path | Role | Purpose |
|---|---|---|---|
| GET | `/discover/availability?crop=&state=&district=&from=&to=&min_qty=` | Bu | Published upcoming crops through visibility projection |
| GET | `/discover/availability/{id}` | Bu | Detail: window, estimate, last confirmed, permitted progress/photos |
| GET | `/opportunities` | F | Open buyer requirements matching my availability or crops, with factors |
| GET | `/matches/{id}` | F, B (party) | Factor explanation `[{factor, status, score, weight, explanation}]` |
| POST | `/matches/{id}/dismiss` | F, B | Hide from my list |

### Enquiries, offers, counter-offers
| Method | Path | Role | Purpose |
|---|---|---|---|
| POST | `/enquiries` | B, F | Start (match / requirement / availability) |
| GET | `/enquiries` · `/enquiries/{id}` | parties | Threads |
| POST | `/enquiries/{id}/messages` | parties | Reply |
| POST | `/offers` | B, F | Create offer (quantity, price per unit, delivery window, terms). Response includes `mandi_reference` |
| GET | `/offers?role=sent|received&status=` · `/offers/{id}` | parties | List / detail with negotiation rounds |
| POST | `/offers/{id}/counter` | party not holding latest proposal | New round |
| POST | `/offers/{id}/accept` | same | Accept latest proposal → creates order (201 with order) |
| POST | `/offers/{id}/reject` | same | Reject |
| POST | `/offers/{id}/withdraw` | proposer | Withdraw own pending proposal |

### Orders, lots and allocation
| Method | Path | Role | Purpose |
|---|---|---|---|
| GET | `/orders` · `/orders/{id}` | parties | Orders with `agreed_quantity`, `allocated_quantity`, `dispatched_quantity`, `received_quantity`, status history |
| POST | `/orders/{id}/status` | party allowed by state machine | Farmer marks allocated produce `ready_for_pickup` and records handover as `in_transit`. Buyer records `delivered` with an explicit `received_quantity` in the order unit. It cannot exceed the dispatched quantity, and a smaller receipt requires a reason. The buyer can then complete the order. Cancellation before dispatch and disputes use the same endpoint. Allocation determines `partially_allocated` and `allocated`. |
| GET/POST | `/orders/{id}/change-requests` | parties | Propose `reduce_quantity` · `extend_delivery_window` · `cancel_remaining` |
| POST | `/order-change-requests/{id}/accept` · `/reject` · `/withdraw` | other party / proposer | Accepting applies the change and recomputes the order status from its allocations |
| GET | `/lots` · `/lots/{id}` | F (owner), B (allocated to their order) | Lots with actual / reserved / dispatched / available |
| PATCH | `/lots/{id}` | F | Grade, notes, discard |
| POST | `/orders/{id}/allocations` | F | `{lot_id, quantity}` → checks same farmer and crop, grade requirement, lot available quantity and order remaining quantity (409 `allocation_exceeds_lot` / `allocation_exceeds_order` / `lot_crop_mismatch`) → order becomes `partially_allocated` or `allocated` |
| POST | `/allocations/{id}/dispatch` · `/release` | F | Mark dispatched / release reservation (release recomputes order status) |
| GET | `/dashboard/buyer` | Bu | Requirements, new matches, offers awaiting response, orders by status, price benchmarks |

## 9. Market intelligence

| Method | Path | Role | Purpose |
|---|---|---|---|
| GET | `/prices/latest?crop=|commodity=&state=&district=&market=` | any | Latest reported observation per market (date, source, unit, stale flag) |
| GET | `/prices/series?commodity=&market=&variety=&from=&to=` | any | Daily min/max/modal (+arrivals) for charts; one unit per response |
| GET | `/prices/compare?commodity=&markets=1,2,3&from=&to=` | any | Market-to-market comparison (same unit only; mismatches listed) |
| GET | `/prices/coverage?commodity=&state=` | any | Days covered, gaps, last reported date — explains empty charts |
| GET | `/prices/reference?crop=&district=&unit=` | any | Nearest comparable references used for offers and selling value |
| POST | `/prices/selling-estimate` | F | Quantity × reference range (with optional farmer costs) — labelled estimate |
| GET/POST/PATCH/DELETE | `/price-alerts` | any | Own alerts |
| GET | `/forecasts?commodity=&market=` | any | Only gate-passing forecasts; otherwise `{available:false, reason}` |
| GET | `/sources/status` | any | Last successful sync / import per source |

### Admin data management
| Method | Path | Role | Purpose |
|---|---|---|---|
| POST | `/admin/imports` | A | Create job from uploaded `media_id` + `source` + options |
| POST | `/admin/imports/{id}/profile` | A | Run profiling |
| GET | `/admin/imports` · `/admin/imports/{id}` | A | Status, profile, counts, unmapped values |
| POST | `/admin/imports/{id}/commit` · `/cancel` | A | Start import / cancel |
| GET | `/admin/imports/{id}/issues` | A | Issue summary by reason and outcome (`flagged` · `quarantined` · `rejected_by_rule`) + download URL of the issues CSV |
| GET | `/admin/quarantine?reason=&status=&source=` | A | Quarantined rows with raw values and provenance |
| POST | `/admin/quarantine/{id}/release` · `/reject` | A | Release into observations (flag 16) with optional corrected unit mapping, or reject with a note; both audited. Bulk: `POST /admin/quarantine/bulk` `{ids, action, note}` |
| GET/POST | `/admin/import-rules` · POST `/admin/import-rules/{id}/approve` · `/retire` | A | Propose / approve / retire source-specific rules (approver ≠ proposer when ≥2 admins) |
| GET | `/admin/sync-runs` · POST `/admin/sync/datagov` | A | Sync history / manual sync (per state). When `DATAGOV_MODE=off` or access is not granted the run is recorded as `not_configured` / `access_denied` and the response says to use historical or manual import |
| GET/PATCH | `/admin/price-conflicts` | A | Review conflicting reports |
| POST | `/admin/forecasts/train` · GET `/admin/forecasts/models` | A | Train candidates; view gate reports |

## 10. Weather and IoT

| Method | Path | Role | Purpose |
|---|---|---|---|
| GET | `/weather/plots/{plot_id}` | F | Current + 7-day forecast, alerts, source, fetched time |
| GET | `/weather/advisories?cycle=` | F | Crop-stage advisories from rules (empty when no rule applies) |
| GET | `/plots/{id}/sensors` | F | Devices on my plot with status |
| GET | `/sensors/{id}/readings?metric=&from=&to=` | F (owner), A | Raw and calibrated series (labelled) |
| POST | `/admin/sensors` · PATCH `/admin/sensors/{id}` | A | Register device, assign plot, retire |
| POST | `/admin/sensors/{id}/token` | A | Rotate device token (shown once) |
| POST | `/admin/sensors/{id}/calibrations` | A | Add calibration with evidence |
| POST | `/admin/sensors/{id}/simulate` | A (dev/demo) | Start/stop simulator for a simulated device |
| POST | `/iot/readings` | S (device token) | Batch ingest `{readings:[{metric, raw_value, recorded_at, seq}]}` → `{accepted, duplicates, rejected}` |

## 11. AI assistant and knowledge

| Method | Path | Role | Purpose |
|---|---|---|---|
| GET/POST | `/assistant/conversations` | F, Bu, A | List / start |
| GET | `/assistant/conversations/{id}` | owner | Messages with citations |
| POST | `/assistant/conversations/{id}/messages` | owner | Send; response streamed (SSE): text chunks, tool-activity events, citations, pending actions |
| POST | `/assistant/actions/{id}/confirm` · `/cancel` | owner | Execute or cancel a proposed write |
| POST | `/tts` | any | `{text, language}` → cached audio URL (server TTS when enabled) |
| GET/POST/PATCH | `/admin/knowledge` · POST `/admin/knowledge/{id}/reindex` | A | Knowledge documents |

## 12. News

| Method | Path | Role | Purpose |
|---|---|---|---|
| GET | `/news?crop=&state=&event_type=` | any | Articles with insights (source, date, confidence) |
| GET | `/news/{id}` | any | Detail |
| GET/POST/PATCH | `/admin/news/sources` | A | Sources |
| PATCH | `/admin/news/insights/{id}` | A | Correct or hide an insight (audited) |

## 13. Notifications

| Method | Path | Role | Purpose |
|---|---|---|---|
| GET | `/notifications?unread=true` | any | List |
| POST | `/notifications/{id}/read` · `/notifications/read-all` | any | Mark read |
| GET | `/notifications/unread-count` | any | Bell badge |

## 14. WhatsApp

| Method | Path | Role | Purpose |
|---|---|---|---|
| GET | `/webhooks/whatsapp` | S (Meta) | Subscription verification |
| POST | `/webhooks/whatsapp` | S (Meta, `X-Hub-Signature-256`) | Inbound messages and status updates |
| POST | `/whatsapp/link-code` | F | Create link code (shown with `wa.me` link) |
| GET | `/whatsapp/link` | F | Mapping status, consent, last message |
| DELETE | `/whatsapp/link` | F | Unlink |
| PATCH | `/whatsapp/consent` | F | Opt in/out of WhatsApp notifications |
| GET | `/admin/whatsapp/mappings` · `/messages` · `/templates` | A | Monitoring |
| POST | `/admin/whatsapp/simulator/inbound` | A (mock mode only) | Simulate an inbound message from a linked test number |

## 15. Admin and analytics

| Method | Path | Role | Purpose |
|---|---|---|---|
| GET | `/admin/users?role=&status=&q=` · GET/PATCH `/admin/users/{id}` | A | Manage users (suspend, reactivate) |
| POST | `/admin/users/{id}/password-reset-link` | A | One-time reset link (24 h), shown once; audited |
| POST | `/admin/users/{id}/sessions/revoke` | A | Sign a user out everywhere; audited |
| GET/POST · DELETE | `/admin/invites` · `/admin/invites/{id}` | A | List, create (link shown once) and revoke admin invites |
| POST | `/admin/users/{id}/sessions/revoke` | A | Revoke sessions |
| POST | `/admin/invites` · GET `/admin/invites` | A | Invite admins |
| GET | `/admin/crop-cycles?status=&crop=&district=` | A | Monitor cycles (read-only) |
| GET | `/admin/procurement/{requirements|availability|offers|orders}` | A | Monitor procurement |
| GET | `/dashboard/admin` | A | Counts, trends, alerts (imports, sync, deliveries, sensors) |
| GET | `/admin/reports/{type}?from=&to=` | A | `users`, `crop_cycles`, `procurement`, `market_data`, `whatsapp` → JSON or CSV |
| GET | `/admin/audit-log?entity=&actor=` | A | Audit trail |
| GET | `/admin/system` | A | Job runs, provider modes (real/mock), last syncs, delivery failures |
| GET/PATCH | `/admin/settings` | A | App settings (stale threshold, match weights, reminder hours) |

## 16. System endpoints

Full paths, exactly as used in ARCHITECTURE.md, INTEGRATIONS.md, `.env.example` and the GitHub Actions workflows:

| Method | Full path | Auth | Purpose |
|---|---|---|---|
| GET | `/api/v1/health` | none | Liveness (process up) — used by Render's health check |
| GET | `/api/v1/health/ready` | none | Readiness (database reachable, migrations current) |
| GET · POST | `/api/v1/webhooks/whatsapp` | Meta verify token · `X-Hub-Signature-256` | Webhook verification and inbound events |
| POST | `/api/v1/iot/readings` | device token | Sensor ingest |
| POST | `/api/v1/internal/jobs/{job_name}` | `Bearer JOBS_SECRET` | Run a scheduled job (not in public OpenAPI) |

---

## 17. Key payloads

### Match factors (`GET /requirements/{id}/matches`)
```json
{
  "items": [{
    "match_id": "0193…",
    "overall_score": "0.82",
    "engine_version": "match-1.0",
    "availability": {
      "id": "0193…", "crop": "Okra", "variety": "Any",
      "expected_from": "2027-02-10", "expected_to": "2027-02-24",
      "quantity_estimate": {"value": "6.000", "unit": "QUINTAL", "is_estimate": true},
      "location": {"level": "district", "district": "North Goa", "state": "Goa"},
      "last_confirmed_at": "2027-01-28T09:12:00+05:30"
    },
    "factors": [
      {"factor": "commodity", "status": "meets", "score": "1.00", "weight": "hard", "explanation": "Okra = Okra"},
      {"factor": "variety", "status": "meets", "score": "1.00", "weight": "0.10", "explanation": "Requirement accepts any variety"},
      {"factor": "quantity", "status": "partial", "score": "0.60", "weight": "0.20", "explanation": "Estimate 6 q covers 60% of the 10 q required"},
      {"factor": "harvest_window", "status": "meets", "score": "1.00", "weight": "0.25", "explanation": "10–24 Feb lies inside the procurement period 5–28 Feb"},
      {"factor": "location", "status": "meets", "score": "0.90", "weight": "0.20", "explanation": "About 18 km from delivery point (limit 50 km)"},
      {"factor": "quality", "status": "unknown", "score": "0.50", "weight": "0.10", "explanation": "Farmer has not stated a grade"},
      {"factor": "price", "status": "meets", "score": "0.85", "weight": "0.15", "explanation": "Asking ₹2,800/q is within the buyer range ₹2,500–3,000/q"}
    ]
  }]
}
```
*(Example values only.)*

### Price record (`GET /prices/latest`)
```json
{
  "commodity": "Tomato", "market": "Mapusa APMC", "district": "North Goa", "state": "Goa",
  "variety": "Local", "grade": "FAQ",
  "reported_date": "2026-11-26",
  "min_price": {"amount": "1800.00", "currency": "INR"},
  "max_price": {"amount": "2400.00", "currency": "INR"},
  "modal_price": {"amount": "2100.00", "currency": "INR"},
  "unit": {"code": "QUINTAL", "confirmed": true, "original": "Quintal"},
  "arrival_qty": null,
  "sources": [{"source": "datagov_api", "retrieved_at": "2026-11-26T20:41:00+05:30"}],
  "is_stale": true, "stale_reason": "Last reported 11 days ago",
  "is_simulated": false
}
```
*(Example values only.)*

### Rules enforced by the API

1. Expected quantities are returned with `"is_estimate": true`; produce lots return actual quantities only and exist only through harvest events.
2. Offers cannot be created by unverified buyers (403 `buyer_not_verified`).
3. Counter/accept/reject on a proposal you made → 409 `not_your_turn`.
4. Accepting when the availability is closed or quantity exceeds the farmer's estimate by more than 20% → 409 with explanation; farmer may still proceed after confirming.
5. Prices are never converted between unconfirmed units; mixed units in a comparison are returned in `excluded` with reasons.
6. Any simulated record in any response carries `is_simulated: true`.
7. Order status moves to `partially_allocated`/`allocated` only from that order's own allocations; recording a harvest never changes an order's status.
8. A perennial crop cycle is never completed by a harvest event; only `retire` ends it.
