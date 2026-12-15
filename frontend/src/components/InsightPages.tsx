// Pages behind the overview's "View analysis", "Risk map" and typology links
// and the header bell. Risk map and risk trend are computed from the ledger
// for the workspace scope; typologies and notifications need the detector
// (alerts) and the alert queue, so typologies says so instead of inventing
// counts, and notifications still reads the demo queue.
import { Activity, Bell, CalendarDays, TrendingUp } from "lucide-react";
import { Link } from "react-router-dom";
import { audit } from "../data/ops";
import { getAlertQueue, getCases } from "../data/queue";
import { fetchRiskByJurisdiction, formatDay, periodLabel } from "../lib/analyticsApi";
import { formatCompactCents } from "../lib/ledgerApi";
import { buildNotifications } from "../lib/records";
import { alertPath, casePath, paths } from "../routes";
import { Header } from "./Header";
import {
  JurisdictionTable, LedgerRiskTrend, LoadGate, NotAvailableCard, useLedgerQuery, useLedgerScopeOptions, useRiskTrend,
} from "./LedgerPanels";
import { Note } from "./OpsParts";
import { StatCards } from "./QueueParts";
import { useApi } from "./useLedger";

export function NotificationsPage({ refreshedMinsAgo }: { refreshedMinsAgo: number }) {
  const items = buildNotifications(getAlertQueue().alerts, getCases().cases, audit.denied, { alert: alertPath, case: casePath, audit: paths.audit });
  return (
    <>
      <Header title="Notifications" subtitle="Breached SLAs, overdue cases and blocked access that need your attention" pill={`${items.length} unread`} refreshedMinsAgo={refreshedMinsAgo} />
      <div className="card" role="region" aria-label="Notifications">
        <h2>Inbox</h2>
        {items.length === 0 ? <p className="empty">You're all caught up.</p> : (
          <ul className="notif-list">
            {items.map((n) => (
              <li key={n.id} className={n.tone}>
                <Bell size={14} aria-hidden />
                <Link to={n.to}><strong>{n.title}</strong><span className="card-sub">{n.sub}</span></Link>
                <span className="right-meta">{n.when}</span>
              </li>
            ))}
          </ul>
        )}
      </div>
    </>
  );
}

export function TypologiesPage() {
  return (
    <>
      <Header title="Typologies" subtitle="Which money-laundering patterns drive alert volume, and the rules that detect them" pill="Needs the detector" />
      <NotAvailableCard title="Alerts by typology" sub="Typology counts are alert counts, and nothing raises alerts yet." panels={["typology_breakdown"]} />
    </>
  );
}

export function RiskMapPage() {
  const { params, key } = useLedgerQuery();
  const load = useApi(`jurisdictions|${key}`, (s) => fetchRiskByJurisdiction(params, s));
  const options = useLedgerScopeOptions();
  return (
    <>
      <Header title="Risk map" subtitle="Ledger activity and high-risk customers by the customer's home jurisdiction"
        pill={load.status === "ok" ? periodLabel(load.data.scope.period) : "Live ledger"} pillTone="teal" scopeOptions={options} />
      <div className="card" role="region" aria-label="Activity by jurisdiction">
        <h2>Activity by jurisdiction</h2>
        <p className="card-sub">Ranked by volume · high-risk means the customer's KYC risk tier, not an alert</p>
        <LoadGate load={load} what="jurisdictions">{(j) => <JurisdictionTable items={j.items} />}</LoadGate>
        <Note>Alert counts by jurisdiction need the detector (ROADMAP step 6).</Note>
      </div>
    </>
  );
}

export function RiskTrendPage() {
  const load = useRiskTrend();
  const options = useLedgerScopeOptions();
  return (
    <>
      <Header title="Risk trend" subtitle="Daily volume by the customer's KYC risk tier for the selected scope"
        pill={load.status === "ok" ? periodLabel(load.data.scope.period) : "Live ledger"} pillTone="teal" scopeOptions={options} />
      {load.status === "ok" && (() => {
        const { points, summary } = load.data;
        const high = points.reduce((n, p) => n + p.high_cents, 0);
        const change = summary.first_to_last_change;
        return (
          <StatCards label="Trend summary" cards={[
            { label: "High-risk volume", value: formatCompactCents(high), note: periodLabel(load.data.scope.period), noteTone: "accent", sub: "", icon: <TrendingUp size={15} />, tone: "red" },
            { label: "Peak day", value: summary.peak_day ? formatDay(summary.peak_day) : "None", note: "Most high-risk volume", noteTone: "warn", sub: "", icon: <CalendarDays size={15} />, tone: "amber" },
            { label: "First to last day", value: change === null ? "No data" : `${change > 0 ? "+" : ""}${(change * 100).toFixed(1)}%`, note: "High-risk volume", noteTone: "accent", sub: "", icon: <Activity size={15} />, tone: "teal" },
          ]} />
        );
      })()}
      <LedgerRiskTrend load={load} link={false} />
      <div className="card" role="region" aria-label="Daily volume">
        <h2>Daily volume</h2>
        <LoadGate load={load} what="daily volume">
          {(t) => (
            <div className="table-scroll">
              <table>
                <thead><tr><th>Date</th><th>High risk</th><th>Medium risk</th><th>Low risk</th></tr></thead>
                <tbody>
                  {[...t.points].reverse().map((p) => {
                    return (
                      <tr key={p.day}>
                        <td>{formatDay(p.day)}</td><td>{formatCompactCents(p.high_cents)}</td>
                        <td>{formatCompactCents(p.medium_cents)}</td><td>{formatCompactCents(p.low_cents)}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </LoadGate>
        <Note>Volume is split by the owning customer's KYC risk tier. Alert-based risk needs the detector (ROADMAP step 6).</Note>
      </div>
    </>
  );
}
