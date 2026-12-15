// Client for the ledger endpoints (/v1/transactions, /v1/customers), and the
// shared request() the auth and audit clients use too. Vite proxies /v1 to
// the backend in dev, so these are same-origin requests.
//
// IDs arrive as strings (int64 would lose precision as a JS number) and money
// as integer cents; both stay that way until display.

export const CHANNELS = [
  "ach", "card", "cash_deposit", "cash_withdrawal", "check",
  "internal_transfer", "p2p", "wire_domestic", "wire_international",
] as const;
export const DIRECTIONS = ["inbound", "outbound", "internal"] as const;
export const CUSTOMER_TYPES = ["individual", "corporate", "msb"] as const;
export const RISK_TIERS = ["low", "medium", "high"] as const;

export type Channel = (typeof CHANNELS)[number];
export type Direction = (typeof DIRECTIONS)[number];
export type CustomerType = (typeof CUSTOMER_TYPES)[number];
export type RiskTier = (typeof RISK_TIERS)[number];

export type LedgerTransaction = {
  tx_id: string;
  ts: string;
  amount_cents: number;
  currency: string;
  channel: string;
  direction: Direction;
  customer_id: string;
  customer_type: string;
  account_id: string;
  counterparty_account_id: string;
  counterparty_account_type: string;
  counterparty_internal: boolean;
  origin_country: string;
  destination_country: string;
  cross_border: boolean;
};

export type LedgerCustomer = {
  customer_id: string;
  customer_type: string;
  business_unit: string;
  industry: string | null;
  income_band: string;
  onboard_date: string;
  close_date: string | null;
  home_branch: number;
  risk_tier: RiskTier;
  account_count: number;
  tx_count: number;
  last_tx_ts: string | null;
};

export type Page<T> = { items: T[]; next_cursor: string | null };

export type TransactionSummary = {
  count: number;
  volume_cents: number;
  cross_border_count: number;
  cross_border_volume_cents: number;
  first_ts: string | null;
  last_ts: string | null;
};

export type CustomerSummary = { count: number; by_risk_tier: Record<string, number>; by_type: Record<string, number> };

export type TransactionQuery = {
  channel?: Channel[];
  direction?: Direction;
  crossBorder?: boolean;
  start?: string;
  end?: string;
  customerId?: string;
  q?: string;
};

export type CustomerQuery = { customerType?: CustomerType[]; riskTier?: RiskTier[]; q?: string };

export type Paging = { limit?: number; cursor?: string | null };

/** What the page should say for each failure status, beyond the server's own detail. */
const HINTS: Record<number, string> = {
  503: "Start Postgres with `docker compose up -d postgres`, and load a dataset with `python -m vigilia.infra.db.loader --data data/synthetic/dev-7`.",
};

export class LedgerApiError extends Error {
  constructor(readonly status: number, message: string, readonly hint?: string) {
    super(message);
    this.name = "LedgerApiError";
  }
}

/** Query string in a stable order; empty values and empty lists are left out. */
export function queryString(params: Record<string, string | number | boolean | string[] | null | undefined>): string {
  const sp = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v === undefined || v === null || v === "") continue;
    if (Array.isArray(v)) v.forEach((x) => sp.append(k, x));
    else sp.append(k, String(v));
  }
  const s = sp.toString();
  return s ? `?${s}` : "";
}

/** Fired on window whenever the API answers 401: the session store listens and shows sign-in. */
export const UNAUTHORIZED_EVENT = "vigilia:unauthorized";

type RequestOptions = { method?: "GET" | "POST" | "PATCH" | "DELETE"; body?: unknown; signal?: AbortSignal };

/**
 * Every /v1 call goes through here: same-origin, so the HttpOnly session
 * cookie rides along. Failures become LedgerApiError (status 0 = API down).
 */
export async function request<T>(path: string, { method = "GET", body, signal }: RequestOptions = {}): Promise<T> {
  const init: RequestInit = {};
  if (method !== "GET") init.method = method;
  if (body !== undefined) {
    init.body = JSON.stringify(body);
    init.headers = { "content-type": "application/json" };
  }
  if (signal) init.signal = signal;
  let res: Response;
  try {
    res = await fetch(`/v1${path}`, Object.keys(init).length ? init : undefined);
  } catch (e) {
    if (e instanceof DOMException && e.name === "AbortError") throw e;
    throw new LedgerApiError(0, "The Vigilia API is not reachable.", "Start it with `python -m uvicorn vigilia.api.main:app --port 8000`.");
  }
  if (res.status === 204) return undefined as T;
  if (res.ok) return (await res.json()) as T;
  const payload = (await res.json().catch(() => null)) as { detail?: unknown } | null;
  // FastAPI's own 422 for a bad query parameter is a list of field errors, not a string.
  const detail = typeof payload?.detail === "string" ? payload.detail : `Request failed (${res.status}).`;
  if (res.status === 401) window.dispatchEvent(new CustomEvent(UNAUTHORIZED_EVENT, { detail }));
  throw new LedgerApiError(res.status, detail, HINTS[res.status]);
}

const get = <T,>(path: string, signal?: AbortSignal) => request<T>(path, { signal });

const txParams = (q: TransactionQuery) => ({
  start: q.start, end: q.end, channel: q.channel, direction: q.direction,
  cross_border: q.crossBorder, customer_id: q.customerId, q: q.q?.trim(),
});
const customerParams = (q: CustomerQuery) => ({ customer_type: q.customerType, risk_tier: q.riskTier, q: q.q?.trim() });

export const fetchTransactions = (q: TransactionQuery, order: "newest" | "oldest", paging: Paging = {}, signal?: AbortSignal) =>
  get<Page<LedgerTransaction>>(`/transactions${queryString({ ...txParams(q), order, limit: paging.limit, cursor: paging.cursor })}`, signal);
export const fetchTransactionSummary = (q: TransactionQuery, signal?: AbortSignal) =>
  get<TransactionSummary>(`/transactions/summary${queryString(txParams(q))}`, signal);
export const fetchCustomers = (q: CustomerQuery, paging: Paging = {}, signal?: AbortSignal) =>
  get<Page<LedgerCustomer>>(`/customers${queryString({ ...customerParams(q), limit: paging.limit, cursor: paging.cursor })}`, signal);
export const fetchCustomerSummary = (q: CustomerQuery, signal?: AbortSignal) =>
  get<CustomerSummary>(`/customers/summary${queryString(customerParams(q))}`, signal);

/** The search box takes one numeric ID; anything else is rejected before it reaches the API. */
export const isIdQuery = (q: string) => /^-?\d{1,20}$/.test(q.trim());

// ---- display helpers (pure, unit-tested) ----

/** 123456 cents -> "$1,234.56" (USD; other currencies get their code). */
export function formatCents(cents: number, currency = "USD"): string {
  const sign = cents < 0 ? "-" : "";
  const abs = Math.abs(cents);
  const whole = Math.floor(abs / 100).toLocaleString("en-US");
  const frac = String(abs % 100).padStart(2, "0");
  return currency === "USD" ? `${sign}$${whole}.${frac}` : `${sign}${whole}.${frac} ${currency}`;
}

/** Compact dollars from cents: 248_000_000_00 -> "$2.48B". */
export function formatCompactCents(cents: number): string {
  const d = cents / 100;
  const abs = Math.abs(d);
  const sign = d < 0 ? "-" : "";
  if (abs >= 1e9) return `${sign}$${(abs / 1e9).toFixed(2)}B`;
  if (abs >= 1e6) return `${sign}$${(abs / 1e6).toFixed(2)}M`;
  if (abs >= 1e3) return `${sign}$${(abs / 1e3).toFixed(1)}K`;
  return `${sign}$${abs.toFixed(2)}`;
}

/** "2026-01-01T04:59:31Z" -> ["Jan 1, 2026", "04:59:31"] in UTC. */
export function utcParts(iso: string): [string, string] {
  const d = new Date(iso);
  const date = d.toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric", timeZone: "UTC" });
  return [date, d.toISOString().slice(11, 19)];
}

/** "2024-01-02" (a calendar date) -> "Jan 2, 2024" with no timezone shift. */
export function formatDate(day: string): string {
  return utcParts(`${day}T00:00:00Z`)[0];
}

/** "34.8%" of a total, or "0%" when there is nothing to divide by. */
export const percent = (part: number, whole: number) => (whole > 0 ? `${((part / whole) * 100).toFixed(1)}%` : "0%");

/** "wire_international" -> "Wire international". */
export function humanize(code: string): string {
  const s = code.replace(/_/g, " ");
  return s.charAt(0).toUpperCase() + s.slice(1);
}

/** Display label back to its API code: "Wire international" -> "wire_international". */
export function codeOf(label: string): string {
  return label.toLowerCase().replace(/ /g, "_");
}

/** Customer type labels: "msb" is an acronym. */
export function customerTypeLabel(t: string): string {
  return t === "msb" ? "MSB" : humanize(t);
}
