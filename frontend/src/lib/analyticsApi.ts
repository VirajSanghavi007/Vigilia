import type { Kpi } from "../data/types";
import type { AlertSeverity } from "./alertsApi";
import { formatCompactCents, queryString, request } from "./ledgerApi";
import type { Scope } from "./scope";

export type PeriodOut = { start: string; end: string };
export type ScopeOut = { period: PeriodOut; unit: string | null; country: string | null };
export type LedgerKpis = { tx_count: number; volume_cents: number; cross_border_count: number; active_customers: number };
export type HourVolume = { hour: number; tx_count: number; volume_cents: number };
export type JurisdictionRisk = {
  country: string; tx_count: number; volume_cents: number; customers: number;
  high_risk_customers: number; high_risk_share: number;
};
export type TopAlert = {
  id: string; customer_name: string; typology: string; severity: AlertSeverity; score: number; amount_cents: number;
};
export type DashboardOut = {
  as_of: string | null; scope: ScopeOut; previous: PeriodOut;
  kpis: LedgerKpis; previous_kpis: LedgerKpis;
  volume_by_hour: HourVolume[]; jurisdictions: JurisdictionRisk[];
  flagged_transactions: number; high_risk_alerts: number; open_cases: number; sla_breaches: number;
  alert_severity: Partial<Record<AlertSeverity, number>>; typology_breakdown: Record<string, number>;
  top_alerts: TopAlert[];
  unavailable: string[];
};
export type JurisdictionsOut = { as_of: string | null; scope: ScopeOut; items: JurisdictionRisk[] };
/** Daily volume split by the owning customer's KYC risk tier. */
export type TrendPoint = { day: string; high_cents: number; medium_cents: number; low_cents: number };
export type RiskTrendOut = {
  as_of: string | null; scope: ScopeOut; points: TrendPoint[];
  summary: { peak_day: string | null; first_to_last_change: number | null };
};
export type UnitOption = { value: string; label: string };
export type ScopeOptionsOut = { as_of: string | null; countries: string[]; units: UnitOption[] };
export type SearchHit = { kind: "transaction" | "account" | "customer"; id: string; label: string };

/** Same labels as the API's UNIT_LABELS: used when scope-options has not loaded or omits a unit with no customers. */
export const UNIT_VALUES: Record<string, string> = {
  "Retail banking": "individual",
  "Corporate banking": "corporate",
  "Payments & remittance": "msb",
};

/**
 * Workspace scope -> API query params. The unit is shown as a label and
 * sent as a customer_type; "All" (or no match) leaves a filter out.
 */
export function scopeParams(scope: Pick<Scope, "range" | "unit" | "jurisdiction">, units: UnitOption[] = []) {
  const unit = scope.unit === "All" ? undefined : units.find((u) => u.label === scope.unit)?.value ?? UNIT_VALUES[scope.unit];
  return { range: scope.range, unit, country: scope.jurisdiction === "All" ? undefined : scope.jurisdiction };
}
type Params = ReturnType<typeof scopeParams>;

export const fetchDashboard = (p: Params, signal?: AbortSignal) =>
  request<DashboardOut>(`/dashboard${queryString(p)}`, { signal });
export const fetchRiskByJurisdiction = (p: Params, signal?: AbortSignal) =>
  request<JurisdictionsOut>(`/analytics/risk-by-jurisdiction${queryString(p)}`, { signal });
export const fetchRiskTrend = (p: Params, signal?: AbortSignal) =>
  request<RiskTrendOut>(`/analytics/risk-trend${queryString(p)}`, { signal });
export const fetchScopeOptions = (signal?: AbortSignal) => request<ScopeOptionsOut>("/scope-options", { signal });
export const searchLedger = (q: string, signal?: AbortSignal) =>
  request<{ items: SearchHit[] }>(`/search${queryString({ q: q.trim() })}`, { signal });

// ---- pure helpers (unit-tested) ----

/** Percent change from `prev` to `cur`; null when there is nothing to compare against. */
export function pctChange(cur: number, prev: number): number | null {
  if (prev === 0) return null;
  return ((cur - prev) / prev) * 100;
}

/** Days in a period ("today" = 1). */
export const periodDays = (p: PeriodOut) => Math.round((Date.parse(p.end) - Date.parse(p.start)) / 86_400_000);

/** "2026-01-01" -> "Jan 1, 2026" (UTC, so it never shifts a day). */
export function formatDay(day: string): string {
  return new Date(`${day}T00:00:00Z`).toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric", timeZone: "UTC" });
}

/** "Jan 1 to Jan 7, 2026", or one day when the period is a single day. Ends are exclusive in the API. */
export function periodLabel(p: PeriodOut): string {
  const last = new Date(Date.parse(p.end) - 86_400_000).toISOString().slice(0, 10);
  if (last === p.start) return formatDay(p.start);
  return `${formatDay(p.start).replace(/, \d{4}$/, "")} to ${formatDay(last)}`;
}

/** The four ledger KPI cards, each compared with the period of the same length just before. */
export function kpiCards(d: DashboardOut): Kpi[] {
  const vs = `vs. previous ${periodDays(d.scope.period) === 1 ? "day" : `${periodDays(d.scope.period)} days`}`;
  const card = (id: keyof LedgerKpis, label: string, value: string, icon: Kpi["icon"]): Kpi => ({
    id, label, value, icon, sub: vs, deltaUnit: "%",
    delta: pctChange(d.kpis[id], d.previous_kpis[id]),
    // Activity moving up or down is neither good nor bad in itself for AML.
    higherIsBetter: null,
  });
  const k = d.kpis;
  return [
    card("tx_count", "Transactions", k.tx_count.toLocaleString("en-US"), "volume"),
    card("volume_cents", "Volume", formatCompactCents(k.volume_cents), "target"),
    card("cross_border_count", "Cross-border", k.cross_border_count.toLocaleString("en-US"), "flag"),
    card("active_customers", "Active customers", k.active_customers.toLocaleString("en-US"), "case"),
  ];
}

/** Hour buckets for the volume chart, in whole dollars. */
export const hourBars = (hours: HourVolume[]) => hours.map((h) => ({ hour: h.hour, value: Math.round(h.volume_cents / 100) }));

/** Trend points for the chart, in whole dollars, with short day labels. */
export function trendSeries(points: TrendPoint[]) {
  return points.map((p) => ({
    date: formatDay(p.day).replace(/, \d{4}$/, ""),
    high: Math.round(p.high_cents / 100), medium: Math.round(p.medium_cents / 100), low: Math.round(p.low_cents / 100),
  }));
}

/** "Last refreshed" text from milliseconds elapsed. */
export function refreshedAgo(ms: number): string {
  const mins = Math.floor(ms / 60_000);
  if (mins < 1) return "just now";
  if (mins < 60) return `${mins} min ago`;
  return `${Math.floor(mins / 60)} h ago`;
}

/** The detector-backed panels the dashboard lists as unavailable, in reader-friendly words. */
export const PANEL_NAMES: Record<string, string> = {
  flagged_transactions: "Flagged transactions",
  high_risk_alerts: "High-risk alerts",
  open_cases: "Open cases",
  false_positive_rate: "False-positive rate",
  sla_breaches: "SLA breaches",
  alert_severity: "Alert severity",
  typology_breakdown: "Typology breakdown",
  top_alerts: "Top alerts",
};

export function alertKpiCards(d: DashboardOut): Kpi[] {
  const metrics = [
    ["flagged_transactions", "flag"], ["high_risk_alerts", "alert"],
    ["open_cases", "case"], ["sla_breaches", "target"],
  ] as const;
  return metrics.map(([id, icon]) => ({
    id, icon, label: PANEL_NAMES[id], value: d[id]?.toLocaleString("en-US") ?? "",
    delta: null, deltaUnit: "%", higherIsBetter: null, sub: "",
  }));
}
