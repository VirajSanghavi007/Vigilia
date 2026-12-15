// In-memory stand-in for the /v1 API (ledger, auth, audit), installed as
// global fetch. It applies the same filters, ordering and keyset paging the
// real API does, so page tests check the query the page sends, not just what
// it renders.
import { vi } from "vitest";
import type { DashboardOut, TopAlert } from "../src/lib/analyticsApi";
import type { AuditEvent } from "../src/lib/auditApi";
import type { ActiveSession, Me } from "../src/lib/authApi";
import type { LedgerCustomer, LedgerTransaction } from "../src/lib/ledgerApi";

const CHANNELS = ["ach", "card", "wire_international"] as const;
const DIRECTIONS = ["inbound", "outbound", "internal"] as const;

/** 30 transactions, newest = tx 1030 at 2026-01-30, oldest = 1001 at 2026-01-01. */
export function makeTransactions(n = 30): LedgerTransaction[] {
  return Array.from({ length: n }, (_, i) => {
    const cross = i % 3 === 0;
    return {
      tx_id: String(1001 + i),
      ts: `2026-01-${String(i + 1).padStart(2, "0")}T10:00:00Z`,
      amount_cents: (i + 1) * 10_000 + 5,
      currency: "USD",
      channel: CHANNELS[i % 3],
      direction: DIRECTIONS[i % 3],
      customer_id: String(500 + (i % 4)),
      customer_type: i % 4 === 3 ? "msb" : "individual",
      account_id: String(7000 + (i % 4)),
      counterparty_account_id: String(9000 + i),
      counterparty_account_type: "external_bank",
      counterparty_internal: i % 3 === 2,
      origin_country: "US",
      destination_country: cross ? "MX" : "US",
      cross_border: cross,
    };
  });
}

export function makeCustomers(n = 30): LedgerCustomer[] {
  const tiers = ["high", "medium", "low"] as const;
  return Array.from({ length: n }, (_, i) => ({
    customer_id: String(500 + i),
    customer_type: i % 5 === 0 ? "corporate" : i % 7 === 0 ? "msb" : "individual",
    business_unit: i % 5 === 0 ? "commercial" : "retail",
    industry: i % 5 === 0 ? "wholesale_trade" : null,
    income_band: "band_2",
    onboard_date: "2024-01-02",
    close_date: null,
    home_branch: 12,
    risk_tier: tiers[Math.min(2, Math.floor(i / 10))],
    account_count: 1 + (i % 3),
    tx_count: 100 + i,
    last_tx_ts: i === 29 ? null : "2026-01-30T10:00:00Z",
  }));
}

export const TEST_ME: Me = {
  user_id: "7", username: "amina", display_name: "Amina Patel", email: "amina@example.com",
  roles: ["analyst"], permissions: ["audit:read", "ledger:read"],
  session_id: "s-current", created_at: "2026-01-02T09:00:00Z", last_login_at: "2026-01-30T08:00:00Z",
};

export function makeSessions(): ActiveSession[] {
  return [
    { session_id: "s-current", device: "Chrome on Windows", ip: "10.0.0.5", started_at: "2026-01-30T08:00:00Z",
      last_active_at: "2026-01-30T09:55:00Z", expires_at: "2026-01-30T20:00:00Z", current: true },
    { session_id: "s-phone", device: "Safari on iOS", ip: null, started_at: "2026-01-29T08:00:00Z",
      last_active_at: "2026-01-29T09:00:00Z", expires_at: "2026-01-29T20:00:00Z", current: false },
  ];
}

const hex = (n: number) => n.toString(16).padStart(64, "0");
/** 30 events, newest = 30. Every third is a denial, every fifth other one a failed sign-in. */
export function makeAuditEvents(n = 30): AuditEvent[] {
  return Array.from({ length: n }, (_, i) => {
    const id = i + 1;
    const denied = id % 3 === 0;
    const failed = !denied && id % 5 === 0;
    const ev: AuditEvent = {
      event_id: String(id),
      occurred_at: `2026-01-${String(id).padStart(2, "0")}T10:00:00Z`,
      actor_user_id: failed ? null : String(1 + (id % 2)),
      actor_username: failed ? null : id % 2 ? "amina" : "ben",
      action: denied ? "auth.access_denied" : failed ? "auth.login_failed" : "auth.login",
      result: denied ? "denied" : failed ? "failure" : "success",
      target: denied ? "GET /v1/audit" : failed ? "mallory" : null,
      ip: "10.0.0.9", user_agent: "test-agent", session_id: null,
      details: denied ? { needed: "audit:read" } : {},
      prev_hash: hex(id - 1), row_hash: hex(id),
    };
    return ev;
  });
}

const PERMISSIONS = [
  { permission: "audit:read", description: "Read the audit log" },
  { permission: "ledger:read", description: "Read transactions and customers" },
  { permission: "users:manage", description: "Create and disable users" },
];

type Reply = { status?: number; body: unknown };
export type FakeApi = {
  calls: URL[];
  /** Every call as "METHOD /path", for asserting writes. */
  requests: string[];
  fetch: ReturnType<typeof vi.fn>;
  failWith: (status: number, detail: unknown) => void;
  sessions: ActiveSession[];
  /** Overrides one path's reply ("/v1/audit/verify", say). */
  reply: (path: string, r: Reply) => void;
};

function page<T>(items: T[], params: URLSearchParams) {
  const limit = Number(params.get("limit") ?? 50);
  const start = Number(params.get("cursor") ?? 0);
  const slice = items.slice(start, start + limit);
  return { items: slice, next_cursor: start + limit < items.length ? String(start + limit) : null };
}

function filterTx(rows: LedgerTransaction[], p: URLSearchParams) {
  const channels = p.getAll("channel");
  const q = p.get("q");
  return rows.filter((x) =>
    (channels.length === 0 || channels.includes(x.channel))
    && (!p.get("direction") || x.direction === p.get("direction"))
    && (!p.get("cross_border") || String(x.cross_border) === p.get("cross_border"))
    && (!p.get("customer_id") || x.customer_id === p.get("customer_id"))
    && (!q || [x.tx_id, x.account_id, x.counterparty_account_id, x.customer_id].includes(q)));
}

function filterCustomers(rows: LedgerCustomer[], p: URLSearchParams) {
  const tiers = p.getAll("risk_tier");
  const types = p.getAll("customer_type");
  const q = p.get("q");
  return rows.filter((x) =>
    (tiers.length === 0 || tiers.includes(x.risk_tier))
    && (types.length === 0 || types.includes(x.customer_type))
    && (!q || x.customer_id === q));
}

const count = (xs: string[]) => xs.reduce<Record<string, number>>((m, k) => ({ ...m, [k]: (m[k] ?? 0) + 1 }), {});

function filterAudit(rows: AuditEvent[], p: URLSearchParams) {
  const actions = p.getAll("action");
  return rows.filter((x) =>
    (actions.length === 0 || actions.includes(x.action))
    && (!p.get("result") || x.result === p.get("result"))
    && (!p.get("actor") || x.actor_username === p.get("actor")));
}

type State = { txs: LedgerTransaction[]; customers: LedgerCustomer[]; audit: AuditEvent[]; sessions: ActiveSession[] };

// ---- analytics (/v1/dashboard, /v1/analytics/*, /v1/scope-options, /v1/search) ----
// Computed from the fake's own transactions and customers with the API's
// rules: periods are whole UTC days ending after the newest transaction day,
// the owner's country is the origin country, the owner's tier comes from the
// customer list (low when the customer is not in it).

const DAY = 86_400_000;
const UNIT_LABELS: Record<string, string> = { individual: "Retail banking", corporate: "Corporate banking", msb: "Payments & remittance" };
const dayOf = (ts: string) => ts.slice(0, 10);
const addDays = (day: string, n: number) => new Date(Date.parse(`${day}T00:00:00Z`) + n * DAY).toISOString().slice(0, 10);

function periodOf(range: string, last: string): { start: string; end: string } | null {
  const end = addDays(last, 1);
  if (range === "today") return { start: last, end };
  if (range === "7d") return { start: addDays(last, -6), end };
  if (range === "mtd") return { start: `${last.slice(0, 8)}01`, end };
  return null;
}

function analyticsRoute(path: string, p: URLSearchParams, st: State): Reply | null {
  const { txs, customers } = st;
  const days = txs.map((x) => dayOf(x.ts)).sort();
  const last = days.at(-1) ?? null;
  if (path === "/v1/scope-options") {
    const types = new Set(customers.map((c) => c.customer_type));
    return { body: {
      as_of: last,
      countries: [...new Set(txs.map((x) => x.origin_country))].sort(),
      units: Object.keys(UNIT_LABELS).filter((u) => types.has(u as never)).map((value) => ({ value, label: UNIT_LABELS[value] })),
    } };
  }
  if (path === "/v1/search") {
    const q = (p.get("q") ?? "").trim();
    if (!/^-?\d{1,19}$/.test(q)) return { status: 400, body: { detail: "IDs only: type a transaction, account or customer ID." } };
    const items = [
      ...txs.filter((x) => x.tx_id === q).map((x) => ({ kind: "transaction", id: q, label: `Transaction ${q} (${x.channel})` })),
      ...[...new Set(txs.map((x) => x.account_id))].filter((a) => a === q).map(() => ({ kind: "account", id: q, label: `Account ${q}` })),
      ...customers.filter((c) => c.customer_id === q).map((c) => ({ kind: "customer", id: q, label: `Customer ${q} (${c.customer_type}, KYC ${c.risk_tier})` })),
    ];
    return { body: { items } };
  }
  if (!["/v1/dashboard", "/v1/analytics/dashboard", "/v1/analytics/risk-by-jurisdiction", "/v1/analytics/risk-trend"].includes(path)) return null;
  if (!last) return { status: 404, body: { detail: "The ledger is empty: load data first." } };
  const period = periodOf(p.get("range") ?? "today", last);
  if (!period) return { status: 400, body: { detail: "Unknown range." } };
  const unit = p.get("unit");
  const country = p.get("country");
  const tier = new Map(customers.map((c) => [c.customer_id, c.risk_tier]));
  const scope = { period, unit, country };
  const inScope = (per: { start: string; end: string }) => txs.filter((x) =>
    dayOf(x.ts) >= per.start && dayOf(x.ts) < per.end
    && (!unit || x.customer_type === unit) && (!country || x.origin_country === country));
  const rows = inScope(period);
  const kpis = (xs: LedgerTransaction[]) => ({
    tx_count: xs.length,
    volume_cents: xs.reduce((s, x) => s + x.amount_cents, 0),
    cross_border_count: xs.filter((x) => x.cross_border).length,
    active_customers: new Set(xs.map((x) => x.customer_id)).size,
  });
  const jurisdictions = [...new Set(rows.map((x) => x.origin_country))].map((c) => {
    const xs = rows.filter((x) => x.origin_country === c);
    const ids = [...new Set(xs.map((x) => x.customer_id))];
    const high = ids.filter((id) => tier.get(id) === "high").length;
    return { country: c, tx_count: xs.length, volume_cents: kpis(xs).volume_cents, customers: ids.length, high_risk_customers: high, high_risk_share: high / ids.length };
  }).sort((a, b) => b.volume_cents - a.volume_cents);
  if (path === "/v1/analytics/risk-by-jurisdiction") return { body: { as_of: last, scope, items: jurisdictions } };
  if (path === "/v1/analytics/risk-trend") {
    const points = [];
    for (let d = period.start; d < period.end; d = addDays(d, 1)) {
      const xs = rows.filter((x) => dayOf(x.ts) === d);
      const sum = (t: string) => xs.filter((x) => (tier.get(x.customer_id) ?? "low") === t).reduce((s, x) => s + x.amount_cents, 0);
      points.push({ day: d, high_cents: sum("high"), medium_cents: sum("medium"), low_cents: sum("low") });
    }
    const peak = points.reduce<(typeof points)[number] | null>((m, x) => (x.high_cents > (m?.high_cents ?? 0) ? x : m), null);
    const first = points[0]?.high_cents ?? 0;
    const lastHigh = points.at(-1)?.high_cents ?? 0;
    return { body: { as_of: last, scope, points, summary: { peak_day: peak?.day ?? null, first_to_last_change: first ? (lastHigh - first) / first : null } } };
  }
  const n = Math.round((Date.parse(period.end) - Date.parse(period.start)) / DAY);
  const previous = { start: addDays(period.start, -n), end: period.start };
  const alerts = [
    { day: 12, severity: "low", score: 38, typology: "Fan-in", status: "new", overdue: false },
    { day: 26, severity: "critical", score: 99, typology: "Structuring", status: "closed", overdue: true },
    { day: 28, severity: "high", score: 83, typology: "Fan-in", status: "escalated", overdue: true },
    { day: 30, severity: "critical", score: 97, typology: "Structuring", status: "in_review", overdue: false },
  ] as const;
  const alertSeverity: DashboardOut["alert_severity"] = {};
  const typologyBreakdown: DashboardOut["typology_breakdown"] = {};
  const topAlerts: TopAlert[] = [];
  const flagged = new Set<string>();
  let highRisk = 0;
  let openCases = 0;
  let breaches = 0;
  for (const a of alerts) {
    const tx = rows.find((x) => x.tx_id === String(1000 + a.day));
    if (!tx) continue;
    flagged.add(tx.tx_id);
    if (a.day >= 28) flagged.add("1027");
    alertSeverity[a.severity] = (alertSeverity[a.severity] ?? 0) + 1;
    typologyBreakdown[a.typology] = (typologyBreakdown[a.typology] ?? 0) + 1;
    if (a.status === "closed") continue;
    if (a.severity === "high" || a.severity === "critical") highRisk++;
    if (a.status === "escalated") openCases++;
    if (a.overdue) breaches++;
    topAlerts.push({
      id: `ALT-${String(a.day).padStart(6, "0")}`, customer_name: `${tx.customer_type === "individual" ? "Individual" : "Corporate"} ${tx.customer_id}`,
      severity: a.severity, typology: a.typology, score: a.score, amount_cents: tx.amount_cents,
    });
  }
  return { body: {
    as_of: last, scope, previous, kpis: kpis(rows), previous_kpis: kpis(inScope(previous)),
    volume_by_hour: Array.from({ length: 24 }, (_, hour) => {
      const xs = rows.filter((x) => Number(x.ts.slice(11, 13)) === hour);
      return { hour, tx_count: xs.length, volume_cents: kpis(xs).volume_cents };
    }),
    jurisdictions,
    flagged_transactions: flagged.size, high_risk_alerts: highRisk, open_cases: openCases, sla_breaches: breaches,
    alert_severity: alertSeverity, typology_breakdown: typologyBreakdown,
    top_alerts: topAlerts.sort((a, b) => b.score - a.score).slice(0, 5),
    unavailable: ["false_positive_rate"],
  } satisfies DashboardOut };
}

function route(method: string, url: URL, st: State, body: unknown): Reply {
  const p = url.searchParams;
  const { txs, customers } = st;
  const path = url.pathname;
  if (path === "/v1/alerts" || path.startsWith("/v1/alerts/")) return { status: 503, body: { detail: "Alerts are not part of the ledger fake" } };
  if (path === "/v1/investigators" || path.startsWith("/v1/investigators/")) return { status: 503, body: { detail: "Investigators are not part of the ledger fake" } };
  const analytics = analyticsRoute(path, p, st);
  if (analytics) return analytics;
  if (path.startsWith("/v1/me/sessions/") && method === "DELETE") {
    const id = decodeURIComponent(path.slice("/v1/me/sessions/".length));
    const i = st.sessions.findIndex((x) => x.session_id === id);
    if (i < 0) return { status: 404, body: { detail: "No such session" } };
    st.sessions.splice(i, 1);
    return { status: 204, body: null };
  }
  if (/^\/v1\/audit\/\d+$/.test(path)) {
    const id = path.slice("/v1/audit/".length);
    const i = st.audit.findIndex((x) => x.event_id === id);
    if (i < 0) return { status: 404, body: { detail: "No such audit event" } };
    const prev = st.audit[i - 1] ?? null;
    return { body: { event: st.audit[i], previous_event_id: prev?.event_id ?? null,
      check: { row_hash_valid: true, linked_to_previous: true, ok: true } } };
  }
  switch (path) {
    case "/v1/auth/login": {
      const b = body as { username?: string; password?: string } | null;
      return b?.password === "correct horse" ? { body: { ...TEST_ME, username: b.username ?? TEST_ME.username } }
        : { status: 401, body: { detail: "Wrong username or password" } };
    }
    case "/v1/auth/logout":
      return { status: 204, body: null };
    case "/v1/auth/options":
      return { body: { sso_enabled: false } };
    case "/v1/me":
      return { body: TEST_ME };
    case "/v1/me/mfa":
      return { body: { available: false, enrolled: false, required: false } };
    case "/v1/me/permissions":
      return { body: { roles: TEST_ME.roles,
        permissions: PERMISSIONS.map((x) => ({ ...x, granted: TEST_ME.permissions.includes(x.permission) })) } };
    case "/v1/me/sessions":
      return { body: st.sessions };
    case "/v1/audit":
      return { body: page([...filterAudit(st.audit, p)].reverse(), p) };
    case "/v1/audit/verify":
      return { body: { ok: true, checked: st.audit.length, head_event_id: st.audit.at(-1)?.event_id ?? null,
        head_hash: st.audit.at(-1)?.row_hash ?? null, first_bad_event_id: null, reason: null, verified_at: "2026-01-30T10:00:00Z" } };
    case "/v1/transactions": {
      const rows = filterTx(txs, p).sort((a, b) => b.ts.localeCompare(a.ts));
      return { body: page(p.get("order") === "oldest" ? rows.reverse() : rows, p) };
    }
    case "/v1/transactions/summary": {
      const rows = filterTx(txs, p);
      const cb = rows.filter((x) => x.cross_border);
      const ts = rows.map((x) => x.ts).sort();
      return { body: {
        count: rows.length, volume_cents: rows.reduce((s, x) => s + x.amount_cents, 0),
        cross_border_count: cb.length, cross_border_volume_cents: cb.reduce((s, x) => s + x.amount_cents, 0),
        first_ts: ts[0] ?? null, last_ts: ts.at(-1) ?? null,
      } };
    }
    case "/v1/customers":
      return { body: page(filterCustomers(customers, p), p) };
    case "/v1/customers/summary": {
      const rows = filterCustomers(customers, p);
      return { body: { count: rows.length, by_risk_tier: count(rows.map((x) => x.risk_tier)), by_type: count(rows.map((x) => x.customer_type)) } };
    }
    default:
      return { status: 404, body: { detail: "Not Found" } };
  }
}

/** Installs the fake as global fetch; undo with vi.unstubAllGlobals(). */
export function installFakeLedgerApi(txs = makeTransactions(), customers = makeCustomers(), audit = makeAuditEvents()): FakeApi {
  const calls: URL[] = [];
  const requests: string[] = [];
  const overrides = new Map<string, Reply>();
  const st: State = { txs, customers, audit, sessions: makeSessions() };
  let failure: Reply | null = null;
  const fetch = vi.fn(async (input: string, init?: RequestInit) => {
    const url = new URL(input, "http://vigilia.test");
    const method = init?.method ?? "GET";
    calls.push(url);
    requests.push(`${method} ${url.pathname}`);
    const body = typeof init?.body === "string" ? JSON.parse(init.body) : null;
    const r = failure ?? overrides.get(url.pathname) ?? route(method, url, st, body);
    if (r.status === 204) return new Response(null, { status: 204 });
    return new Response(JSON.stringify(r.body), { status: r.status ?? 200, headers: { "content-type": "application/json" } });
  });
  vi.stubGlobal("fetch", fetch);
  return {
    calls, requests, fetch, sessions: st.sessions,
    failWith: (status, detail) => { failure = { status, body: { detail } }; },
    reply: (path, r) => { overrides.set(path, r); },
  };
}
