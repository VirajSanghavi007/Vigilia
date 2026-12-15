import type { Case, QueueAlert, Severity } from "../data/types";
import { LedgerApiError, queryString, utcParts, type LedgerTransaction } from "./ledgerApi";

export type AlertStatus = "new" | "in_review" | "escalated" | "closed";
export type AlertSeverity = Lowercase<Severity>;
export type AlertTypology = "Structuring" | "Rapid pass-through" | "Fan-in" | "Fan-out" | "Cycle" | "Large cash";

export interface AlertOut {
  id: string;
  rule: string;
  rule_name: string;
  typology: AlertTypology;
  severity: AlertSeverity;
  score: number;
  status: AlertStatus;
  customer_id: number;
  customer_name: string;
  customer_type: "Corporate" | "Individual";
  amount_cents: number;
  tx_count: number;
  transaction_ids: number[];
  detected_at: string;
  due_at: string;
  assignee: string | null;
  narrative: string;
}

export type AlertDetail = AlertOut & { transactions: LedgerTransaction[] };
export type AlertPage = { items: AlertOut[]; total: number };
export interface AlertSummary {
  total: number;
  by_status: Partial<Record<AlertStatus, number>>;
  by_severity: Partial<Record<AlertSeverity, number>>;
  by_typology: Partial<Record<AlertTypology, number>>;
}
export interface AlertQuery {
  status?: AlertStatus[];
  severity?: AlertSeverity[];
  typology?: AlertTypology[];
  customer_id?: number;
  limit?: number;
  offset?: number;
}
export type AlertPatch = { status?: AlertStatus; assignee?: string | null; note?: string };

const development = (import.meta as ImportMeta & { env?: { DEV?: boolean } }).env?.DEV;

export async function requestJson<T>(url: string, init: RequestInit = {}): Promise<T> {
  const signal = init.signal ?? undefined;
  let response: Response;
  try {
    response = await fetch(url, { credentials: "include", ...init });
  } catch (error) {
    if (signal?.aborted || (error instanceof DOMException && error.name === "AbortError")) throw error;
    throw new LedgerApiError(0, "The Vigilia API is not reachable.");
  }
  if (response.ok) {
    return response.json().catch(() => { throw new LedgerApiError(response.status, "The alerts API returned invalid JSON."); });
  }
  if (development && response.status === 500 && response.headers.get("content-type") === "text/plain"
    && await response.clone().text() === "") {
    throw new LedgerApiError(0, "The Vigilia API is not reachable.");
  }
  const payload = await response.json().catch(() => null) as { detail?: unknown } | null;
  throw new LedgerApiError(response.status, typeof payload?.detail === "string" ? payload.detail : `Request failed (${response.status}).`);
}

async function requestAlert<T>(path: string, signal?: AbortSignal, patch?: AlertPatch): Promise<T> {
  const init: RequestInit = { signal };
  if (patch !== undefined) {
    init.method = "PATCH";
    init.headers = { "content-type": "application/json" };
    init.body = JSON.stringify(patch);
  }
  return requestJson<T>(`/v1/alerts${path}`, init);
}

export const fetchAlerts = (query: AlertQuery = {}, signal?: AbortSignal) =>
  requestAlert<AlertPage>(queryString({ ...query }), signal);
export const fetchAlertSummary = (signal?: AbortSignal) => requestAlert<AlertSummary>("/summary", signal);
export const fetchAlert = (id: string, signal?: AbortSignal) => requestAlert<AlertDetail>(`/${encodeURIComponent(id)}`, signal);
export const patchAlert = (id: string, patch: AlertPatch) => requestAlert<AlertOut>(`/${encodeURIComponent(id)}`, undefined, patch);

export async function fetchAlertRegister(signal: AbortSignal, status?: AlertStatus): Promise<AlertOut[]> {
  const items = new Map<string, AlertOut>();
  let offset = 0;
  do {
    const page = await fetchAlerts({ status: status ? [status] : undefined, limit: 50, offset }, signal);
    for (const item of page.items) items.set(item.id, item);
    offset += page.items.length;
    if (!page.items.length || offset >= page.total) break;
  } while (!signal.aborted);
  return [...items.values()];
}

export const canUseDemoAlerts = (error: LedgerApiError) => [0, 401, 503].includes(error.status);
export const isApiAlertId = (id: string | undefined): id is string => /^ALT-\d{6}$/.test(id ?? "");

const severityLabel: Record<AlertSeverity, Severity> = { critical: "Critical", high: "High", medium: "Medium", low: "Low" };
const statusLabel = { new: "New", in_review: "In review", escalated: "Escalated", closed: "Closed" } as const;
export type QueueAlertRow = Omit<QueueAlert, "status"> & { status: QueueAlert["status"] | "Closed" };

const MINUTE = 60_000;
const HOUR = 60 * MINUTE;
export const DAY = 24 * HOUR;

function duration(ms: number): string {
  if (ms >= DAY) return `${Math.floor(ms / DAY)}d ${Math.floor((ms % DAY) / HOUR)}h`;
  if (ms >= HOUR) return `${Math.floor(ms / HOUR)}h ${Math.floor((ms % HOUR) / MINUTE)}m`;
  return `${Math.max(1, Math.floor(ms / MINUTE))}m`;
}

export function ledgerClock(asOf: string | null | undefined, fallback: number = Date.now()): number {
  const start = asOf ? Date.parse(`${asOf}T00:00:00Z`) : Number.NaN;
  return Number.isFinite(start) ? start + DAY : fallback;
}

export function relativeDetection(iso: string, now = Date.now()): string {
  const age = now - Date.parse(iso);
  if (Math.abs(age) < MINUTE) return "Just now";
  return age < 0 ? `In ${duration(-age)}` : `${duration(age)} ago`;
}

export function alertDeadline(iso: string, now = Date.now()) {
  const remaining = Date.parse(iso) - now;
  const breached = remaining < 0;
  return {
    text: breached ? `Breached by ${duration(-remaining)}` : remaining === 0 ? "Due now" : `Due in ${duration(remaining)}`,
    breached,
    today: !breached && new Date(iso).toISOString().slice(0, 10) === new Date(now).toISOString().slice(0, 10),
  };
}

export function toQueueAlert(alert: AlertOut, now = Date.now()): QueueAlertRow {
  const deadline = alertDeadline(alert.due_at, now);
  return {
    id: alert.id, entity: alert.customer_name, entityId: String(alert.customer_id), entityType: alert.customer_type,
    severity: severityLabel[alert.severity], typology: alert.typology, rule: alert.rule_name, amount: alert.amount_cents / 100,
    txCount: alert.tx_count, score: alert.score, detected: relativeDetection(alert.detected_at, now),
    sla: deadline.text, slaBreached: deadline.breached, assignee: alert.assignee, status: statusLabel[alert.status],
    narrative: alert.narrative, customerRisk: "Unavailable", linked: `${alert.tx_count} flagged transactions`,
    nextStep: "Review the flagged transactions and document the triage decision.",
  };
}

export function toCase(alert: AlertOut, now = Date.now()): Case | undefined {
  if (alert.status !== "escalated") return undefined;
  const deadline = alertDeadline(alert.due_at, now);
  const [dueDate, dueTime] = utcParts(alert.due_at);
  return {
    id: alert.id, opened: `Opened ${utcParts(alert.detected_at)[0]}`, entity: alert.customer_name,
    entityId: String(alert.customer_id), entityType: alert.customer_type, type: alert.typology, typeSub: alert.rule_name,
    priority: severityLabel[alert.severity], status: "Escalated", investigator: alert.assignee, alerts: 1,
    due: `${dueDate} · ${dueTime}`, dueNote: deadline.text, overdue: deadline.breached, dueToday: deadline.today,
  };
}
