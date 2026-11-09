import { afterEach, describe, expect, it, vi } from "vitest";
import {
  LedgerApiError, codeOf, customerTypeLabel, fetchCustomerSummary, fetchCustomers, fetchTransactionSummary, fetchTransactions,
  formatCents, formatCompactCents, formatDate, humanize, isIdQuery, percent, queryString, utcParts,
} from "../../src/lib/ledgerApi";

afterEach(() => vi.unstubAllGlobals());

function stubFetch(impl: (url: string, init?: RequestInit) => Promise<Response> | Response) {
  const f = vi.fn(async (url: string, init?: RequestInit) => impl(url, init));
  vi.stubGlobal("fetch", f);
  return f;
}
const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });

describe("queryString", () => {
  it("keeps insertion order, repeats array keys and skips empty values", () => {
    expect(queryString({ a: "1", b: undefined, c: null, d: "", e: ["x", "y"], f: false, g: 0 })).toBe("?a=1&e=x&e=y&f=false&g=0");
  });
  it("returns nothing for no params or an empty list", () => {
    expect(queryString({})).toBe("");
    expect(queryString({ channel: [] })).toBe("");
  });
  it("encodes reserved characters", () => {
    expect(queryString({ cursor: "a+b/c=" })).toBe("?cursor=a%2Bb%2Fc%3D");
  });
});

describe("request builders", () => {
  it("maps the transaction query to API parameter names", async () => {
    const f = stubFetch(() => json({ items: [], next_cursor: null }));
    await fetchTransactions({ channel: ["ach", "card"], direction: "inbound", crossBorder: false, customerId: "5", q: " 42 ", start: "s", end: "e" },
      "oldest", { limit: 25, cursor: "c1" });
    expect(f.mock.calls[0][0]).toBe("/v1/transactions?start=s&end=e&channel=ach&channel=card&direction=inbound&cross_border=false&customer_id=5&q=42&order=oldest&limit=25&cursor=c1");
  });
  it("leaves paging out of summaries and an empty query bare", async () => {
    const f = stubFetch(() => json({}));
    await fetchTransactionSummary({ crossBorder: true });
    await fetchCustomers({});
    await fetchCustomerSummary({ customerType: ["msb"], riskTier: ["high", "low"], q: "7" });
    expect(f.mock.calls.map((c) => c[0])).toEqual([
      "/v1/transactions/summary?cross_border=true",
      "/v1/customers",
      "/v1/customers/summary?customer_type=msb&risk_tier=high&risk_tier=low&q=7",
    ]);
  });
  it("passes the abort signal through", async () => {
    const f = stubFetch(() => json({ items: [], next_cursor: null }));
    const ctl = new AbortController();
    await fetchCustomers({}, {}, ctl.signal);
    expect(f.mock.calls[0][1]).toEqual({ signal: ctl.signal });
  });
  it("returns the parsed body on success", async () => {
    stubFetch(() => json({ count: 3, by_risk_tier: {}, by_type: {} }));
    await expect(fetchCustomerSummary({})).resolves.toEqual({ count: 3, by_risk_tier: {}, by_type: {} });
  });
});

describe("errors", () => {
  const fail = async (p: Promise<unknown>) => { try { await p; } catch (e) { return e as LedgerApiError; } throw new Error("did not throw"); };

  it("turns a 503 into the server detail plus how to start Postgres", async () => {
    stubFetch(() => json({ detail: "Ledger database unavailable" }, 503));
    const e = await fail(fetchCustomers({}));
    expect(e).toBeInstanceOf(LedgerApiError);
    expect([e.status, e.message]).toEqual([503, "Ledger database unavailable"]);
    expect(e.hint).toContain("docker compose up -d postgres");
  });
  it("keeps a 400 detail without a hint", async () => {
    stubFetch(() => json({ detail: "Search takes a numeric transaction, account or customer ID" }, 400));
    const e = await fail(fetchTransactions({ q: "x" }, "newest"));
    expect([e.status, e.message, e.hint]).toEqual([400, "Search takes a numeric transaction, account or customer ID", undefined]);
  });
  it("summarizes FastAPI's list-shaped 422 and a non-JSON body", async () => {
    stubFetch(() => json({ detail: [{ loc: ["query", "limit"], msg: "bad" }] }, 422));
    expect((await fail(fetchCustomers({}))).message).toBe("Request failed (422).");
    stubFetch(() => new Response("<html>oops</html>", { status: 502 }));
    expect((await fail(fetchCustomers({}))).message).toBe("Request failed (502).");
  });
  it("reports an unreachable API as status 0 with the uvicorn command", async () => {
    stubFetch(() => { throw new TypeError("fetch failed"); });
    const e = await fail(fetchCustomers({}));
    expect(e.status).toBe(0);
    expect(e.hint).toContain("uvicorn vigilia.api.main:app");
  });
  it("rethrows aborts untouched so callers can ignore them", async () => {
    const abort = new DOMException("aborted", "AbortError");
    stubFetch(() => { throw abort; });
    await expect(fetchCustomers({})).rejects.toBe(abort);
  });
});

describe("isIdQuery", () => {
  it.each(["1", " 42 ", "-7", "12345678901234567890"])("accepts %j", (q) => expect(isIdQuery(q)).toBe(true));
  it.each(["", "abc", "1.5", "1 2", "123456789012345678901", "12a"])("rejects %j", (q) => expect(isIdQuery(q)).toBe(false));
});

describe("formatting", () => {
  it("formats cents exactly, with sign and currency", () => {
    expect(formatCents(123456)).toBe("$1,234.56");
    expect(formatCents(5)).toBe("$0.05");
    expect(formatCents(-100)).toBe("-$1.00");
    expect(formatCents(0)).toBe("$0.00");
    expect(formatCents(250, "EUR")).toBe("2.50 EUR");
  });
  it("compacts at B, M and K boundaries", () => {
    expect(formatCompactCents(248_000_000_000)).toBe("$2.48B");
    expect(formatCompactCents(100_000_000_000)).toBe("$1.00B");
    expect(formatCompactCents(99_999_999_999)).toBe("$1000.00M");
    expect(formatCompactCents(100_000_000)).toBe("$1.00M");
    expect(formatCompactCents(100_000)).toBe("$1.0K");
    expect(formatCompactCents(99_999)).toBe("$999.99");
    expect(formatCompactCents(-4_650_150)).toBe("-$46.5K");
  });
  it("splits timestamps in UTC whatever the offset", () => {
    expect(utcParts("2026-01-01T04:59:31Z")).toEqual(["Jan 1, 2026", "04:59:31"]);
    expect(utcParts("2026-01-01T23:30:00-05:00")).toEqual(["Jan 2, 2026", "04:30:00"]);
  });
  it("keeps the UTC date at both ends of the UTC day, whatever the machine's zone", () => {
    // Any zone off UTC by 31+ minutes moves one of these two onto another local date.
    expect(utcParts("2026-01-01T00:30:00Z")[0]).toBe("Jan 1, 2026");
    expect(utcParts("2026-01-01T23:30:00Z")[0]).toBe("Jan 1, 2026");
  });
  it("formats calendar dates without a timezone shift", () => {
    expect(formatDate("2024-01-02")).toBe("Jan 2, 2024");
    expect(formatDate("2024-12-31")).toBe("Dec 31, 2024");
  });
  it("round-trips codes and labels", () => {
    expect(humanize("wire_international")).toBe("Wire international");
    expect(humanize("")).toBe("");
    expect(humanize("cash_deposit_structured")).toBe("Cash deposit structured");
    expect(codeOf("Cash deposit structured")).toBe("cash_deposit_structured");
    expect(codeOf("Wire international")).toBe("wire_international");
    expect(codeOf(humanize("cash_withdrawal"))).toBe("cash_withdrawal");
    expect(customerTypeLabel("msb")).toBe("MSB");
    expect(customerTypeLabel("corporate")).toBe("Corporate");
  });
  it("gives a one-decimal share and 0% for an empty whole", () => {
    expect(percent(1, 3)).toBe("33.3%");
    expect(percent(5, 5)).toBe("100.0%");
    expect(percent(5, 0)).toBe("0%");
  });
});
