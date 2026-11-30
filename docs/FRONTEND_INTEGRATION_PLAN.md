# Frontend to backend integration, part 2 (plan, 2026-11-30)

Scope: ROADMAP 14.1 (Overview), 14.14 (typologies, risk map, risk trend), 14.0.5 (scope filters
server-side), 14.0.6 (list conventions and header search), 14.0.8 ("Last refreshed").
Out of scope: detector, model, alerts, auth hardening, deployment, `src/vigilia/ml/synthetic/`,
the Postgres to Memgraph write path, and the ledger loader's write path.

Decision (Viraj, 2026-11-30): **option A**, raw bounded aggregates, no new migration.

## What the ledger can and cannot answer

The ledger holds customers, accounts, transactions and the audit trail. It has **no alerts, scores,
typology labels or dispositions** (labels are excluded on purpose: they are evaluation data). So:

| Panel | Source after this change |
|---|---|
| KPIs: transaction volume, count, cross-border share, active customers, with deltas vs previous period | ledger (new) |
| Volume by hour | ledger (new) |
| Jurisdiction hotspots, risk map | ledger: volume and tx count per account country, plus share of customers in KYC tier `high` per country. Labelled "KYC risk tier", never "model risk" |
| Risk trend | ledger: daily volume split by the owning customer's KYC tier (high / medium). Labelled as KYC-tier volume, not alert counts |
| Recent activity | existing `GET /v1/audit?limit=8` (needs `audit:read`; a user without it sees "needs audit:read", not mock data) |
| Flagged, high-risk alerts, open cases, false-positive rate, SLA breaches, severity, typology breakdown, top alerts table, `/typologies` page | **"Not available yet: needs the detector (ROADMAP step 6)"** empty state. No mock numbers on the Overview. |
| `jurisdiction_risk` reference list ("elevated" countries) | not built: it is reference data that needs a source decision; the map shows KYC share only |

## Endpoints (all under `/v1`, all `Depends(require_permission(LEDGER_READ))`)

1. `GET /v1/dashboard?range=&unit=&country=` returns `{as_of, period:{start,end}, previous:{start,end},
   kpis:{tx_count, volume_cents, cross_border_count, active_customers, previous:{...}},
   volume_by_hour:[24 x {hour, tx_count, volume_cents}], jurisdictions:[{country, tx_count,
   volume_cents, customers, high_risk_customers}], unavailable:[...names of alert-backed panels]}`.
2. `GET /v1/analytics/risk-by-jurisdiction?range=&unit=&country=`: the jurisdiction list on its own.
3. `GET /v1/analytics/risk-trend?range=&unit=&country=`: `[{day, high_cents, medium_cents, low_cents}]`
   plus summary `{peak_day, first_to_last_change}`.
4. `GET /v1/analytics/typologies`: not built. The page shows the "needs detector" state client-side
   (an endpoint returning an empty list would just be a fake contract).
5. `GET /v1/scope-options` returns `{countries:[...], units:[...], as_of}` so the Jurisdiction dropdown
   lists real countries instead of countries scraped from mock alerts.
6. `GET /v1/search?q=` (header global search): numeric `q` matches `tx_id`, `account_id`,
   `customer_id` exactly; returns `[{kind: transaction|account|customer, id, label}]`, at most 10.
   Clicking a hit opens the Transactions or Customers page with that ID searched. Non-numeric text
   returns 400 with "IDs only for now" (same rule as `parse_search` today; there are no names in the
   ledger to search).

## Scope mapping (14.0.5)

- `range` (`today|7d|mtd`) is resolved **on the server against the ledger's last day**
  (`max(day)` from `tx_daily_rollup`), not the browser clock, because the synthetic ledger's dates
  are not "now". The response carries `as_of` and the resolved `period`, and the header shows
  "Data as of <date>". Explicit `start`/`end` are also accepted (max span 31 days, so every query
  is bounded).
- `unit` maps 1:1 to `customer_type` (`Corporate banking`=corporate, `Retail banking`=individual,
  `Payments & remittance`=msb), the same mapping `unitOf()` already uses.
- `country` filters on the owning account's country (see below).
- `typology` and `minScore` have no ledger meaning. They stay client-side for the still-mock alert
  and case pages and are ignored (and shown as disabled with a tooltip) on ledger-backed pages.
- Transactions and Customers pages also send `unit`/`country` (new optional params on the
  existing endpoints) so their server-side counts match the scope.

"Owning" side of a transaction: the src account for outbound and internal, the dst account for
inbound (matches the existing direction semantics). Its customer gives `unit` and KYC tier; its
account gives `country`.

## Read path (layering)

- `domain/analytics/__init__.py`: frozen dataclasses (`AnalyticsScope`, `DashboardSummary`,
  `HourBucket`, `JurisdictionRow`, `TrendPoint`, `SearchHit`), range resolution as a pure function
  (`resolve_period(range, last_day)`, unit-to-type mapping), validation, and the `LedgerAnalytics`
  Protocol. No psycopg2/fastapi.
- `infra/db/analytics_repo.py`: `PostgresLedgerAnalytics`, reusing `PostgresLedgerReader`'s
  read-only pool settings (read-only transaction, 15 s statement timeout, UTC), SQL from fixed
  fragments with bound params only. `get_ledger_analytics()` factory in `infra/db/__init__.py`.
- `api/v1/routers/analytics.py` + `api/v1/schemas/analytics.py`; `/v1/search` in the same router.

## Rollup decision

The current rollup has no customer type or country, so scoped aggregates cannot use it.

- **A (chosen): raw aggregates over a bounded range, no new migration.** Range is capped at 31
  days (about 350k of the 8.7M rows on dev-7); the queries use the `(ts, tx_id)` index and hash-join
  the 70k accounts and 10k customers in memory. Unscoped KPIs keep using `tx_daily_rollup`.
  Benchmark target: p50 under 500 ms for a full month, scoped. If it misses, fall back to B.
  No loader or write-path change, so no collision with parts 1 and 3.
- **B: migration 0004 with a segment rollup** `(day, hour, direction, customer_type, country,
  kyc_tier)` kept by `apply_rollups` in the loader. Faster (tens of ms) but touches the load path
  and adds a frozen backfill; better done in part 3 if A is too slow.

## 14.0.6 list conventions

- Transactions and Customers already page server-side with keyset cursors and have summary counts.
  Added: `unit`/`country` params (above), and **sort** on Customers (`sort=last_tx|tx_count|id`)
  where a keyset over `customer_activity` is cheap. Transactions stay time-ordered (newest or oldest
  first): arbitrary sort over 8.7M rows needs indexes per column, which I'd leave open.
- Tab counts on those pages come from the `/summary` endpoints with the same scope.
- Export stays open (needs audited, signed exports: 14.0.4 territory).

## 14.0.8 "Last refreshed"

Each ledger fetch records its completion time in the hook (`useLedger`), and the header shows
"refreshed N min ago" from it (ticking every 30 s) plus a refresh button. Polling vs push stays
open: the ledger only changes on a load, so manual refresh is enough until alerts exist.

## Frontend

- `lib/analyticsApi.ts` (fetchers for the endpoints above, scope to query params).
- `Overview` reads `/v1/dashboard` + `/v1/audit` and renders explicit "not available yet" cards for
  alert-backed panels; the mock `getDashboard()` stays only for the alert pages that are still mock.
- `InsightPages`: risk map and risk trend wired; typologies page shows the needs-detector state.
- `Header`: global search wired to `/v1/search`; Jurisdiction options from `/v1/scope-options`
  on ledger pages; "Data as of" and "Last refreshed".
- Vitest: `tests/fakeLedgerApi.ts` extended with the new routes.

## Tests and checks

- Unit (mocked): domain range resolution and validation; router param parsing, permission 403,
  error mapping (400/503); repo SQL building.
- Smoke: app starts and `/v1/dashboard` answers through a fake `LedgerAnalytics`.
- Integration: real Postgres (`postgres_available` fixture, loud failure locally per CLAUDE.md),
  seeded with a tiny ledger with known answers (hour buckets, country rows, KYC split, search hits).
- pytest `-n 20`, vitest, `mutate.py` on the domain and repo modules, ruff, bandit.
- `docs/BENCHMARK.md`: latency of each endpoint on dev-7 (today / 7d / month, scoped and unscoped).
- ROADMAP 14.0.5, 14.0.6, 14.0.8, 14.1, 14.14 updated with done / still open.
