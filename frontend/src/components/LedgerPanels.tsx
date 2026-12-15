import { ChevronRight } from "lucide-react";
import { Link } from "react-router-dom";
import {
  Bar, BarChart, CartesianGrid, Cell, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis,
} from "recharts";
import {
  PANEL_NAMES, fetchDashboard, fetchRiskTrend, hourBars, pctChange, scopeParams, trendSeries,
  type DashboardOut, type JurisdictionRisk, type RiskTrendOut,
} from "../lib/analyticsApi";
import { actionLabel, fetchAuditEvents, resultLabel } from "../lib/auditApi";
import { formatDelta } from "../lib/format";
import { formatCents, formatCompactCents, utcParts } from "../lib/ledgerApi";
import { alertPath, auditPath, paths } from "../routes";
import type { ScopeFilterOptions } from "./Header";
import { ApiErrorNote } from "./LedgerParts";
import { useLedgerMeta } from "./LedgerMeta";
import { Note } from "./OpsParts";
import { useScope } from "./ScopeContext";
import { useApi, type Load } from "./useLedger";

export const DETECTOR_GAP = "Not available yet: needs the detector (ROADMAP step 6).";
const axis = { fontSize: 10, fill: "var(--muted)" };

/** Header filter choices for ledger pages: the countries and units that exist in the ledger. */
export function useLedgerScopeOptions(): ScopeFilterOptions {
  const meta = useLedgerMeta();
  const o = meta?.options.status === "ok" ? meta.options.data : null;
  return { jurisdictions: o?.countries ?? [], typologies: [], units: o?.units.map((u) => u.label), ledger: true };
}

/**
 * The workspace scope as API params, plus a request key that changes with
 * the scope and with every refresh, so panels refetch on either.
 */
export function useLedgerQuery() {
  const { scope } = useScope();
  const meta = useLedgerMeta();
  const units = meta?.options.status === "ok" ? meta.options.data.units : [];
  const params = scopeParams(scope, units);
  return { params, key: `${params.range}|${params.unit ?? ""}|${params.country ?? ""}|${meta?.nonce ?? 0}` };
}

export function useDashboard(): Load<DashboardOut> {
  const { params, key } = useLedgerQuery();
  return useApi(`dashboard|${key}`, (s) => fetchDashboard(params, s));
}

export function useRiskTrend(): Load<RiskTrendOut> {
  const { params, key } = useLedgerQuery();
  return useApi(`trend|${key}`, (s) => fetchRiskTrend(params, s));
}

/** A card body for a load that is not ok yet: loading text or the API error. */
export function LoadGate<T>({ load, what, children }: { load: Load<T>; what: string; children: (data: T) => React.ReactNode }) {
  if (load.status === "loading") return <p className="empty" aria-busy="true">Loading {what}…</p>;
  if (load.status === "error") return <ApiErrorNote error={load.error} />;
  return <>{children(load.data)}</>;
}

export function PendingCard<T>({ title, load, what }: { title: string; load: Load<T>; what: string }) {
  return (
    <div className="card" role="region" aria-label={title}>
      <h2>{title}</h2>
      <LoadGate load={load} what={what}>{() => null}</LoadGate>
    </div>
  );
}

/** A panel the API cannot fill until the detector exists. */
export function NotAvailableCard({ title, sub, panels = [], notice = DETECTOR_GAP }: {
  title: string; sub?: string; panels?: string[]; notice?: string;
}) {
  return (
    <div className="card not-available" role="region" aria-label={title}>
      <h2>{title}</h2>
      {sub && <p className="card-sub">{sub}</p>}
      <Note tone="warn">{notice}</Note>
      {panels.length > 0 && (
        <p className="card-sub">Waiting on it: {panels.map((p) => PANEL_NAMES[p] ?? p).join(", ")}.</p>
      )}
    </div>
  );
}

export function DashboardAlertPanel({ load, panel, title, children }: {
  load: Load<DashboardOut>; panel: keyof DashboardOut; title: string; children: (d: DashboardOut) => React.ReactNode;
}) {
  if (load.status !== "ok") return <PendingCard title={title} load={load} what={title.toLowerCase()} />;
  if (load.data.unavailable.includes(panel)) return <NotAvailableCard title={title} />;
  return <>{children(load.data)}</>;
}

export function TopAlerts({ alerts }: { alerts: DashboardOut["top_alerts"] }) {
  return (
    <section className="card table-card" aria-label="Top alerts">
      <div className="card-head">
        <div><h2>Top alerts</h2><p className="card-sub">Highest-scoring open alerts</p></div>
        <Link className="link" to={paths.alerts}>Review alert queue <ChevronRight size={13} /></Link>
      </div>
      <div className="table-scroll">
        <table>
          <thead><tr><th>Alert</th><th>Customer</th><th>Typology</th><th>Severity</th><th>Score</th><th>Amount</th></tr></thead>
          <tbody>
            {alerts.map((a) => (
              <tr key={a.id}>
                <td><Link className="link" to={alertPath(a.id)}>{a.id}</Link></td>
                <td>{a.customer_name}</td>
                <td>{a.typology}</td>
                <td><span className={`sev ${a.severity}`}>{a.severity[0].toUpperCase() + a.severity.slice(1)}</span></td>
                <td className="num">{a.score}</td>
                <td className="num">{formatCents(a.amount_cents)}</td>
              </tr>
            ))}
            {alerts.length === 0 && <tr><td colSpan={6} className="empty">No open alerts in the selected scope</td></tr>}
          </tbody>
        </table>
      </div>
    </section>
  );
}

/** Daily volume split by the owning customer's KYC tier. Not alerts: the ledger has none yet. */
export function LedgerRiskTrend({ load, link = true }: { load: Load<RiskTrendOut>; link?: boolean }) {
  return (
    <div className="card chart-card" role="region" aria-label="Risk trend">
      <div className="card-head">
        <div>
          <h2>Risk trend</h2>
          <p className="card-sub">Daily volume by the customer's KYC risk tier · USD</p>
        </div>
        {link && <Link className="link" to={paths.riskTrend}>View analysis <ChevronRight size={13} /></Link>}
      </div>
      <LoadGate load={load} what="risk trend">
        {(t) => {
          const data = trendSeries(t.points);
          const dot = data.length < 3;
          return (
            <>
              <div className="legend">
                <span><span className="dot" style={{ background: "var(--critical)" }} />High-risk customers</span>
                <span><span className="dot" style={{ background: "var(--medium)" }} />Medium</span>
                <span><span className="dot" style={{ background: "var(--accent)" }} />Low</span>
              </div>
              <div className="chart-box">
                <ResponsiveContainer width="100%" height="100%">
                  <LineChart data={data} margin={{ top: 6, right: 8, left: 0, bottom: 0 }}>
                    <CartesianGrid stroke="var(--grid)" vertical={false} />
                    <XAxis dataKey="date" tick={axis} tickLine={false} axisLine={false} interval={data.length > 10 ? 6 : 0} />
                    <YAxis tick={axis} tickLine={false} axisLine={false} tickFormatter={(v: number) => formatCompactCents(v * 100)} />
                    <Tooltip />
                    <Line type="monotone" dataKey="low" stroke="var(--accent)" strokeWidth={1.5} dot={dot} strokeOpacity={0.6} />
                    <Line type="monotone" dataKey="medium" stroke="var(--medium)" strokeWidth={1.5} dot={dot} />
                    <Line type="monotone" dataKey="high" stroke="var(--critical)" strokeWidth={2} dot={dot} />
                  </LineChart>
                </ResponsiveContainer>
              </div>
            </>
          );
        }}
      </LoadGate>
    </div>
  );
}

/** Transaction volume by UTC hour, with the change against the previous period. */
export function HourlyVolume({ d }: { d: DashboardOut }) {
  const data = hourBars(d.volume_by_hour);
  const max = Math.max(0, ...data.map((x) => x.value));
  const delta = pctChange(d.kpis.volume_cents, d.previous_kpis.volume_cents);
  return (
    <div className="card chart-card" role="region" aria-label="Transaction monitoring">
      <div className="card-head">
        <div><h2>Transaction monitoring</h2><p className="card-sub">Volume by hour · UTC</p></div>
      </div>
      <div className="vol-head">
        <span className="big">{formatCompactCents(d.kpis.volume_cents)}</span>
        <span className="delta neutral">{delta === null ? "no prior data" : `${formatDelta(delta)} vs. previous period`}</span>
      </div>
      <div className="chart-box">
        <ResponsiveContainer width="100%" height="100%">
          <BarChart data={data} margin={{ top: 6, right: 0, left: 0, bottom: 0 }} barCategoryGap={2}>
            <XAxis dataKey="hour" tick={axis} tickLine={false} axisLine={false} interval={5}
              tickFormatter={(h: number) => `${String(h).padStart(2, "0")}:00`} />
            <Tooltip cursor={{ fill: "var(--grid)" }} />
            <Bar dataKey="value" radius={[2, 2, 0, 0]}>
              {data.map((x) => (
                <Cell key={x.hour} fill={max > 0 && x.value === max ? "var(--accent-dark)" : x.value > max * 0.6 ? "var(--accent)" : "var(--bar-muted)"} />
              ))}
            </Bar>
          </BarChart>
        </ResponsiveContainer>
      </div>
    </div>
  );
}

const share = (x: number) => `${(x * 100).toFixed(1)}%`;

/** Jurisdictions ranked by volume, with the share of high-risk (KYC) customers in each. */
export function JurisdictionTable({ items, limit }: { items: JurisdictionRisk[]; limit?: number }) {
  const rows = limit ? items.slice(0, limit) : items;
  if (rows.length === 0) return <p className="empty">No transactions in the current filters.</p>;
  return (
    <div className="table-scroll">
      <table>
        <thead><tr><th>Jurisdiction</th><th>Transactions</th><th>Volume</th><th>Customers</th><th>High-risk customers</th></tr></thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.country}>
              <td className="id-cell">{r.country}</td>
              <td>{r.tx_count.toLocaleString("en-US")}</td>
              <td>{formatCompactCents(r.volume_cents)}</td>
              <td>{r.customers.toLocaleString("en-US")}</td>
              <td className={r.high_risk_share > 0 ? "bad" : undefined}>{r.high_risk_customers.toLocaleString("en-US")} ({share(r.high_risk_share)})</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function Hotspots({ d }: { d: DashboardOut }) {
  return (
    <div className="card" role="region" aria-label="Geographic risk">
      <div className="card-head">
        <div><h2>Geographic risk</h2><p className="card-sub">Customer home jurisdiction · by volume</p></div>
        <Link className="link" to={paths.riskMap}>Risk map <ChevronRight size={13} /></Link>
      </div>
      <JurisdictionTable items={d.jurisdictions} limit={5} />
    </div>
  );
}

/** The latest audit events. Needs audit:read, which not every ledger reader has. */
export function RecentActivity() {
  const meta = useLedgerMeta();
  const load = useApi(`recent-audit|${meta?.nonce ?? 0}`, (s) => fetchAuditEvents({}, { limit: 8 }, s));
  return (
    <div className="card" role="region" aria-label="Recent activity">
      <div className="card-head">
        <div><h2>Recent activity</h2><p className="card-sub">Latest audited actions</p></div>
        <Link className="link" to={paths.audit}>View log <ChevronRight size={13} /></Link>
      </div>
      {load.status === "error" && load.error.status === 403
        ? <Note>Needs audit:read: ask an administrator for the auditor role to see recent activity.</Note>
        : (
          <LoadGate load={load} what="recent activity">
            {(page) => page.items.length === 0 ? <p className="empty">No audited actions yet.</p> : (
              <ul className="activity">
                {page.items.map((e) => {
                  const [day, time] = utcParts(e.occurred_at);
                  return (
                    <li key={e.event_id}>
                      <div>
                        <div className="act-title"><Link to={auditPath(e.event_id)}>{actionLabel(e.action)}</Link></div>
                        <div className="act-sub">{e.actor_username ?? "system"} · {resultLabel(e.result)} · {day} {time}</div>
                      </div>
                    </li>
                  );
                })}
              </ul>
            )}
          </LoadGate>
        )}
    </div>
  );
}
