import { afterEach, describe, expect, it, vi } from "vitest";
import {
  alertDeadline, canUseDemoAlerts, ledgerClock, fetchAlert, fetchAlertRegister, fetchAlerts, fetchAlertSummary, isApiAlertId,
  patchAlert, relativeDetection, toCase, toQueueAlert, type AlertOut,
} from "../../src/lib/alertsApi";
import { LedgerApiError } from "../../src/lib/ledgerApi";
import { getSession } from "../../src/lib/session";
import { installFakeAlertsApi, makeAlert } from "../fakeAlertsApi";

afterEach(() => vi.unstubAllGlobals());

const now = Date.parse("2026-03-07T09:00:00Z");

describe("ledgerClock", () => {
  it("is the end of the ledger's last day, in UTC", () => {
    expect(ledgerClock("2026-01-01", 0)).toBe(Date.parse("2026-01-02T00:00:00Z"));
  });

  it("falls back to the given time when there is no usable as-of date", () => {
    expect(ledgerClock(null, 42)).toBe(42);
    expect(ledgerClock(undefined, 42)).toBe(42);
    expect(ledgerClock("not a date", 42)).toBe(42);
  });
});

describe("alert mappings", () => {
  it("maps customer, severity, money, status, timestamps and assignment into the queue", () => {
    expect(toQueueAlert(makeAlert(), now)).toMatchObject({
      id: "ALT-000123", entity: "Acme Trading LLC", entityId: "1042", entityType: "Corporate", severity: "High",
      typology: "Structuring", rule: "Cash structuring below $10k", amount: 45230.05, txCount: 1, score: 87,
      detected: "2d 22h ago", sla: "Due in 1h 22m", slaBreached: false, status: "New", assignee: null,
      narrative: "Flagged cash deposits across five days.",
    });
    const cases: [AlertOut["severity"], AlertOut["status"], string, string][] = [
      ["critical", "in_review", "Critical", "In review"], ["medium", "escalated", "Medium", "Escalated"],
      ["low", "closed", "Low", "Closed"],
    ];
    for (const [severity, status, level, label] of cases) {
      expect(toQueueAlert(makeAlert({ severity, status, assignee: "amina" }), now)).toMatchObject({
        severity: level, status: label, assignee: "amina",
      });
    }
  });

  it("maps escalated alerts to cases with the same ID, and excludes other statuses", () => {
    expect(toCase(makeAlert(), now)).toBeUndefined();
    expect(toCase(makeAlert({ status: "closed" }), now)).toBeUndefined();
    expect(toCase(makeAlert({ status: "escalated", assignee: "amina" }), now)).toEqual({
      id: "ALT-000123", opened: "Opened Mar 4, 2026", entity: "Acme Trading LLC", entityId: "1042",
      entityType: "Corporate", type: "Structuring", typeSub: "Cash structuring below $10k",
      priority: "High", status: "Escalated", investigator: "amina", alerts: 1,
      due: "Mar 7, 2026 · 10:22:00", dueNote: "Due in 1h 22m", overdue: false, dueToday: true,
    });
  });

  it("formats recent and future detections and distinguishes breaches from the deadline", () => {
    expect(relativeDetection("2026-03-07T08:59:45Z", now)).toBe("Just now");
    expect(relativeDetection("2026-03-07T09:03:00Z", now)).toBe("In 3m");
    expect(relativeDetection("2026-03-07T08:57:00Z", now)).toBe("3m ago");
    expect(alertDeadline("2026-03-07T08:59:30Z", now)).toEqual({ text: "Breached by 1m", breached: true, today: false });
    expect(alertDeadline("2026-03-07T09:00:00Z", now)).toEqual({ text: "Due now", breached: false, today: true });
    expect(alertDeadline("2026-03-08T09:01:00Z", now)).toEqual({ text: "Due in 1d 0h", breached: false, today: false });
  });

  it("matches only contract IDs and allows demo fallback only for unavailable reads", () => {
    expect(isApiAlertId("ALT-000123")).toBe(true);
    expect(isApiAlertId("ALT-92841")).toBe(false);
    expect(isApiAlertId("AML-000123")).toBe(false);
    expect(isApiAlertId(undefined)).toBe(false);
    expect([0, 401, 503, 403, 404, 500].map((s) => canUseDemoAlerts(new LedgerApiError(s, ""))))
      .toEqual([true, true, true, false, false, false]);
  });
});

describe("alerts client", () => {
  it("uses the four same-origin endpoints, repeated filters, cookie credentials and an explicit null assignment", async () => {
    const api = installFakeAlertsApi([makeAlert({ assignee: "ben" })]);
    const signal = new AbortController().signal;
    const list = await fetchAlerts({
      status: ["new", "in_review"], severity: ["high", "critical"], typology: ["Structuring", "Fan-in"],
      customer_id: 1042, limit: 50, offset: 0,
    }, signal);
    expect(list).toMatchObject({ total: 1, items: [{ id: "ALT-000123" }] });
    expect(api.calls[0].url.search).toBe("?status=new&status=in_review&severity=high&severity=critical&typology=Structuring&typology=Fan-in&customer_id=1042&limit=50&offset=0");
    expect(api.fetch.mock.calls[0][1]?.signal).toBe(signal);
    await expect(fetchAlertSummary()).resolves.toEqual({
      total: 1, by_status: { new: 1 }, by_severity: { high: 1 }, by_typology: { Structuring: 1 },
    });
    await expect(fetchAlert("ALT-000123")).resolves.toMatchObject({ transactions: [{ tx_id: "1001" }] });
    await expect(patchAlert("ALT-000123", { assignee: null, note: "Reviewed" })).resolves.toMatchObject({ assignee: null });
    expect(api.calls.map(({ url, method, credentials }) => [url.pathname, method, credentials])).toEqual([
      ["/v1/alerts", "GET", "include"], ["/v1/alerts/summary", "GET", "include"],
      ["/v1/alerts/ALT-000123", "GET", "include"], ["/v1/alerts/ALT-000123", "PATCH", "include"],
    ]);
    expect(api.calls.at(-1)?.patch).toEqual({ assignee: null, note: "Reviewed" });
    expect(api.fetch.mock.calls.at(-1)?.[1]?.headers).toEqual({ "content-type": "application/json" });
  });

  it("fetches subsequent offsets for the full filtered register", async () => {
    const seed = Array.from({ length: 51 }, (_, index) => makeAlert({
      id: `ALT-${String(index).padStart(6, "0")}`, status: "escalated",
    }));
    const api = installFakeAlertsApi([...seed, makeAlert()]);
    const alerts = await fetchAlertRegister(new AbortController().signal, "escalated");
    expect(alerts).toEqual(seed);
    expect(api.calls.map((call) => [call.url.searchParams.get("offset"), call.url.searchParams.get("status")]))
      .toEqual([["0", "escalated"], ["50", "escalated"]]);
  });

  it("uses ledger errors without signing out on 401 and preserves aborts", async () => {
    const api = installFakeAlertsApi();
    api.fail.set("GET /v1/alerts", 401);
    await expect(fetchAlerts()).rejects.toMatchObject({ status: 401, message: "Test failure (401)" });
    expect(getSession().status).toBe("signed-in");
    api.fail.set("GET /v1/alerts", 0);
    await expect(fetchAlerts()).rejects.toMatchObject({ status: 0, message: "The Vigilia API is not reachable." });
    api.fetch.mockResolvedValueOnce(new Response("malformed"));
    await expect(fetchAlerts()).rejects.toMatchObject({ status: 200, message: "The alerts API returned invalid JSON." });
    api.fetch.mockResolvedValueOnce(new Response(JSON.stringify({ detail: [] }), { status: 422 }));
    await expect(fetchAlerts()).rejects.toMatchObject({ status: 422, message: "Request failed (422)." });
    const controller = new AbortController();
    const aborted = new DOMException("Aborted", "AbortError");
    controller.abort();
    api.fetch.mockRejectedValueOnce(aborted);
    await expect(fetchAlerts({}, controller.signal)).rejects.toBe(aborted);
  });
});
