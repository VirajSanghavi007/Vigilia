import { vi } from "vitest";
import type { AlertOut, AlertPatch } from "../src/lib/alertsApi";
import { makeTransactions } from "./fakeLedgerApi";

export function makeAlert(overrides: Partial<AlertOut> = {}): AlertOut {
  return {
    id: "ALT-000123", rule: "structuring_cash", rule_name: "Cash structuring below $10k",
    typology: "Structuring", severity: "high", score: 87, status: "new",
    customer_id: 1042, customer_name: "Acme Trading LLC", customer_type: "Corporate",
    amount_cents: 4_523_005, tx_count: 1, transaction_ids: [1001],
    detected_at: "2026-03-04T10:22:00Z", due_at: "2026-03-07T10:22:00Z",
    assignee: null, narrative: "Flagged cash deposits across five days.", ...overrides,
  };
}

type Call = { url: URL; method: string; credentials?: RequestCredentials; patch?: AlertPatch };

function counts(values: string[]) {
  const tally: Record<string, number> = {};
  for (const value of values) tally[value] = (tally[value] ?? 0) + 1;
  return tally;
}

export function installFakeAlertsApi(seed: AlertOut[] = [makeAlert()], asOf?: string) {
  const rows = new Map(seed.map((alert) => [alert.id, alert]));
  const calls: Call[] = [];
  const fail = new Map<string, number>();
  const respond = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });
  const fetch = vi.fn(async (input: string, init?: RequestInit) => {
    const url = new URL(input, "http://vigilia.test");
    const method = init?.method ?? "GET";
    const patch = typeof init?.body === "string" ? JSON.parse(init.body) as AlertPatch : undefined;
    calls.push({ url, method, credentials: init?.credentials, patch });
    const failure = fail.get(`${method} ${url.pathname}`);
    if (failure === 0) throw new TypeError("Failed to fetch");
    if (failure) return respond({ detail: `Test failure (${failure})` }, failure);

    const values = [...rows.values()];
    if (url.pathname === "/v1/scope-options" && asOf) return respond({ as_of: asOf, countries: [], units: [] });
    if (url.pathname === "/v1/alerts/summary") {
      return respond({
        total: rows.size, by_status: counts(values.map((a) => a.status)),
        by_severity: counts(values.map((a) => a.severity)), by_typology: counts(values.map((a) => a.typology)),
      });
    }
    if (url.pathname === "/v1/alerts") {
      const params = url.searchParams;
      const matches = (key: string, value: string) => !params.has(key) || params.getAll(key).includes(value);
      const items = values.filter((a) => matches("status", a.status) && matches("severity", a.severity)
        && matches("typology", a.typology) && matches("customer_id", String(a.customer_id)))
        .sort((a, b) => b.score - a.score || b.detected_at.localeCompare(a.detected_at));
      const offset = Number(params.get("offset") ?? 0);
      return respond({ items: items.slice(offset, offset + Number(params.get("limit") ?? 50)), total: items.length });
    }
    const row = rows.get(decodeURIComponent(url.pathname.slice("/v1/alerts/".length)));
    if (!row) return respond({ detail: "No such alert" }, 404);
    if (method === "PATCH" && patch) {
      if (patch.status && !["new", "in_review", "escalated", "closed"].includes(patch.status)) {
        return respond({ detail: "Invalid status" }, 400);
      }
      const updated = { ...row };
      if (patch.status !== undefined) updated.status = patch.status;
      if (patch.assignee !== undefined) updated.assignee = patch.assignee;
      rows.set(row.id, updated);
      return respond(updated);
    }
    const transactions = makeTransactions(3).filter((tx) => row.transaction_ids.includes(Number(tx.tx_id)));
    return respond({ ...row, transactions });
  });
  vi.stubGlobal("fetch", fetch);
  return { calls, fetch, fail, rows };
}
