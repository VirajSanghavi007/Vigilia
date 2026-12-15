import { afterEach, describe, expect, it, vi } from "vitest";
import { autoAssignAlerts, fetchInvestigators, suggestedInvestigator, toInvestigatorAssignment } from "../../src/lib/investigatorsApi";
import { installFakeAlertsApi, makeAlert } from "../fakeAlertsApi";

afterEach(() => vi.unstubAllGlobals());

const now = Date.parse("2026-03-07T09:00:00Z");

describe("investigatorsApi", () => {
  it("fetches workload and triggers auto-assign with cookie credentials", async () => {
    const api = installFakeAlertsApi([makeAlert({ id: "ALT-000123" })], "2026-03-06");
    const signal = new AbortController().signal;
    const workload = await fetchInvestigators(signal);
    expect(workload.unassigned_open_alerts).toBe(1);
    expect(workload.items.map((i) => i.username)).toEqual(["amina", "ben"]);
    expect(api.fetch.mock.calls[0][1]?.signal).toBe(signal);

    const result = await autoAssignAlerts(5);
    expect(result.assigned_count).toBe(1);
    expect(result.assigned[0].assignee).toBe("amina");
    expect(api.calls.map(({ url, method, credentials, body }) => [url.pathname, method, credentials, body])).toEqual([
      ["/v1/investigators", "GET", "include", undefined],
      ["/v1/investigators/auto-assign", "POST", "include", { limit: 5 }],
    ]);
  });

  it("propagates API errors and aborts", async () => {
    const api = installFakeAlertsApi();
    api.fail.set("GET /v1/investigators", 403);
    await expect(fetchInvestigators()).rejects.toMatchObject({ status: 403, message: "Test failure (403)" });

    const controller = new AbortController();
    const aborted = new DOMException("Aborted", "AbortError");
    controller.abort();
    api.fetch.mockRejectedValueOnce(aborted);
    await expect(fetchInvestigators(controller.signal)).rejects.toBe(aborted);
  });
});

describe("investigators helpers", () => {
  it("picks the investigator with fewest open alerts and breaks ties by username", () => {
    expect(suggestedInvestigator([])).toBeNull();
    expect(suggestedInvestigator([
      { user_id: "1", username: "zoe", display_name: "Zoe", roles: ["analyst"], open_alerts: 1, breached_slas: 0, closed_alerts: 0 },
      { user_id: "2", username: "ben", display_name: "Ben", roles: ["analyst"], open_alerts: 1, breached_slas: 0, closed_alerts: 0 },
      { user_id: "3", username: "amina", display_name: "Amina", roles: ["analyst"], open_alerts: 3, breached_slas: 0, closed_alerts: 0 },
    ])?.username).toBe("ben");
  });

  it("maps unassigned and assigned alerts to desk rows", () => {
    const inv = { user_id: "2", username: "ben", display_name: "Ben Chen", roles: ["auditor"], open_alerts: 1, breached_slas: 0, closed_alerts: 2 };
    const unassigned = toInvestigatorAssignment(makeAlert(), inv, now);
    expect(unassigned).toMatchObject({
      id: "ALT-000123",
      kind: "Alert · New",
      priority: "High",
      owner: null,
      suggested: "Ben Chen",
      suggestedUsername: "ben",
      suggestedNote: "1 open",
      action: "Assign",
      late: false,
    });
    const assigned = toInvestigatorAssignment(makeAlert({ status: "escalated", assignee: "amina", due_at: "2026-03-07T08:00:00Z" }), inv, now);
    expect(assigned).toMatchObject({
      kind: "Alert · Escalated",
      owner: "amina",
      suggested: null,
      suggestedUsername: null,
      action: "Review",
      late: true,
    });
  });
});
