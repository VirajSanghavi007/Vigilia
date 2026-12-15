import type { AlertSeverity, AlertTypology } from "./alertsApi";
import { request } from "./ledgerApi";

export const RULE_STATUSES = ["active", "testing", "disabled"] as const;
export const REPORT_STATUSES = ["draft", "in_review", "filed"] as const;
export const TYPOLOGIES = ["Structuring", "Rapid pass-through", "Fan-in", "Fan-out", "Cycle", "Large cash"] as const;
export const SEVERITIES = ["critical", "high", "medium", "low"] as const;

export interface RuleInput {
  key: string;
  name: string;
  typology: AlertTypology;
  severity: AlertSeverity;
  description: string;
}

export interface DetectionRule extends RuleInput {
  status: typeof RULE_STATUSES[number];
  created_by: string;
  created_at: string;
  updated_at: string;
  alert_count: number;
  open_alert_count: number;
}

export interface SarReport {
  id: string;
  title: string;
  status: typeof REPORT_STATUSES[number];
  alert_ids: string[];
  customer_id: number;
  narrative: string;
  created_by: string;
  created_at: string;
  filed_at: string | null;
}

export const fetchRules = (signal: AbortSignal) => request<DetectionRule[]>("/rules", { signal });
export const fetchRule = (key: string, signal: AbortSignal) => request<DetectionRule>("/rules/" + encodeURIComponent(key), { signal });
export const createRule = (body: RuleInput) => request<DetectionRule>("/rules", { method: "POST", body });
export const updateRule = (key: string, body: Pick<DetectionRule, "status" | "description">) =>
  request<DetectionRule>("/rules/" + encodeURIComponent(key), { method: "PATCH", body });

export const fetchReports = (signal: AbortSignal) => request<SarReport[]>("/reports", { signal });
export const fetchReport = (id: string, signal: AbortSignal) => request<SarReport>("/reports/" + encodeURIComponent(id), { signal });
export const createReport = (body: { title: string; alert_ids: string[] }) => request<SarReport>("/reports", { method: "POST", body });
export const updateReport = (id: string, body: Pick<SarReport, "title" | "status" | "narrative">) =>
  request<SarReport>("/reports/" + encodeURIComponent(id), { method: "PATCH", body });
