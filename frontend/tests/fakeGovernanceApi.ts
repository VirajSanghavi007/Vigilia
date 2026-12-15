import { vi } from "vitest";
import type { DetectionRule, SarReport } from "../src/lib/governanceApi";

const NOW = "2026-09-28T12:00:00Z";

function rule(key: string, name: string, severity: DetectionRule["severity"], status: DetectionRule["status"], count: number): DetectionRule {
  return {
    key, name, severity, status, typology: "Fan-in", description: name + " description",
    created_by: "system", created_at: NOW, updated_at: NOW, alert_count: count, open_alert_count: Math.floor(count / 2),
  };
}

function report(id: string, status: SarReport["status"]): SarReport {
  return {
    id, title: "Evidence review", status, customer_id: 7, alert_ids: ["ALT-000001"], narrative: "Alert evidence",
    created_by: "alice", created_at: NOW, filed_at: status === "filed" ? NOW : null,
  };
}

const json = (value: unknown, status = 200) => new Response(JSON.stringify(value), {
  status, headers: { "content-type": "application/json" },
});

export function installFakeGovernanceApi() {
  const fallback = globalThis.fetch;
  const rules = [
    rule("TM-014", "Velocity anomaly", "critical", "active", 14),
    rule("SC-003", "Screening rule", "medium", "active", 2),
    rule("TM-041", "Testing rule", "low", "testing", 0),
  ];
  const reports = [
    report("SAR-2026-0144", "filed"),
    report("SAR-2026-0147", "in_review"),
    report("SAR-2026-0148", "draft"),
  ];
  const requests: { url: string; method: string; body: unknown }[] = [];
  const fetch = vi.fn(async (input: URL | RequestInfo, init?: RequestInit) => {
    const url = String(input);
    const route = /^\/v1\/(rules|reports)(?:\/([^/]+))?$/.exec(url);
    if (!route) return fallback(input, init);
    const id = route[2] && decodeURIComponent(route[2]);
    const method = init?.method ?? "GET";
    const body = init?.body ? JSON.parse(String(init.body)) : {};
    requests.push({ url, method, body });
    if (route[1] === "rules") {
      const existing = rules.find((row) => row.key === id);
      if (method === "PATCH" && existing) return json(Object.assign(existing, body));
      if (method === "POST") {
        const row = { ...rule(body.key, body.name, body.severity, "testing", 0), ...body };
        rules.unshift(row);
        return json(row, 201);
      }
      return id ? existing ? json(existing) : json({ detail: "Rule not found" }, 404) : json(rules);
    }
    const existing = reports.find((row) => row.id === id);
    if (method === "PATCH" && existing) {
      Object.assign(existing, body);
      existing.filed_at = existing.status === "filed" ? NOW : null;
      return json(existing);
    }
    if (method === "POST") {
      if (body.alert_ids.some((alert: string) => !["ALT-000001", "ALT-000002"].includes(alert))) {
        return json({ detail: "Provide one or more existing alert IDs." }, 422);
      }
      const row = {
        ...report("SAR-2026-" + String(146 + reports.length).padStart(4, "0"), "draft"),
        ...body, narrative: body.alert_ids.map((alert: string) => alert + ": Prefilled evidence").join("\n\n"),
      };
      reports.unshift(row);
      return json(row, 201);
    }
    return id ? existing ? json(existing) : json({ detail: "Report not found" }, 404) : json(reports);
  });
  vi.stubGlobal("fetch", fetch);
  return { requests };
}
