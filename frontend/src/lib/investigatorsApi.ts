import type { Severity } from "../data/types";
import { alertDeadline, requestJson, type AlertOut, type AlertSeverity, type AlertStatus } from "./alertsApi";
import { utcParts } from "./ledgerApi";

export interface InvestigatorOut {
  user_id: string;
  username: string;
  display_name: string;
  roles: string[];
  open_alerts: number;
  breached_slas: number;
  closed_alerts: number;
}

export interface InvestigatorsOut {
  items: InvestigatorOut[];
  unassigned_open_alerts: number;
}

export interface AutoAssignOut {
  assigned: AlertOut[];
  assigned_count: number;
}

export interface LiveAssignment {
  id: string;
  kind: string;
  entity: string;
  typology: string;
  priority: Severity;
  owner: string | null;
  ownerNote: string;
  deadline: string;
  deadlineNote: string;
  late: boolean;
  suggested: string | null;
  suggestedUsername: string | null;
  suggestedNote: string;
  action: "Assign" | "Review";
}

const severityLabel: Record<AlertSeverity, Severity> = {
  critical: "Critical",
  high: "High",
  medium: "Medium",
  low: "Low",
};

const statusLabel: Record<AlertStatus, string> = {
  new: "New",
  in_review: "In review",
  escalated: "Escalated",
  closed: "Closed",
};

export const fetchInvestigators = (signal?: AbortSignal) =>
  requestJson<InvestigatorsOut>("/v1/investigators", { signal });

export const autoAssignAlerts = (limit = 10) =>
  requestJson<AutoAssignOut>("/v1/investigators/auto-assign", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ limit }),
  });

export function suggestedInvestigator(investigators: InvestigatorOut[]): InvestigatorOut | null {
  if (investigators.length === 0) return null;
  return [...investigators].sort((a, b) => a.open_alerts - b.open_alerts || a.username.localeCompare(b.username))[0];
}

export function toInvestigatorAssignment(
  alert: AlertOut,
  suggested: InvestigatorOut | null,
  now = Date.now(),
): LiveAssignment {
  const deadline = alertDeadline(alert.due_at, now);
  const [dueDate, dueTime] = utcParts(alert.due_at);
  const unowned = !alert.assignee;
  return {
    id: alert.id,
    kind: `Alert · ${statusLabel[alert.status]}`,
    entity: alert.customer_name,
    typology: `${alert.typology} · ${alert.rule_name}`,
    priority: severityLabel[alert.severity],
    owner: alert.assignee,
    ownerNote: unowned ? "Awaiting assignment" : "Assigned",
    deadline: `${dueDate} · ${dueTime}`,
    deadlineNote: deadline.text,
    late: deadline.breached,
    suggested: unowned ? (suggested?.display_name ?? null) : null,
    suggestedUsername: unowned ? (suggested?.username ?? null) : null,
    suggestedNote: !unowned ? "" : suggested ? `${suggested.open_alerts} open` : "No eligible investigator",
    action: unowned ? "Assign" : "Review",
  };
}
