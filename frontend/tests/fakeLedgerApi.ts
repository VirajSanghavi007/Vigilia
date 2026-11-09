// In-memory stand-in for the /v1 API (ledger, auth, audit), installed as
// global fetch. It applies the same filters, ordering and keyset paging the
// real API does, so page tests check the query the page sends, not just what
// it renders.
import { vi } from "vitest";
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

function route(method: string, url: URL, st: State, body: unknown): Reply {
  const p = url.searchParams;
  const { txs, customers } = st;
  const path = url.pathname;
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
    case "/v1/me":
      return { body: TEST_ME };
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
