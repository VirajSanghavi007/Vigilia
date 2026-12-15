// Customers, read from the ledger API (/v1/customers). The risk tier shown is
// the profile tier assigned at onboarding (a ledger field), not a model score;
// KYC workflow, reviews and owners do not exist in the backend yet and say so.
import { useState } from "react";
import { ClipboardCheck, FileClock, ShieldAlert, UserCheck, Users } from "lucide-react";
import { Link } from "react-router-dom";
import {
  CUSTOMER_TYPES, RISK_TIERS, codeOf, customerTypeLabel, fetchCustomerSummary, fetchCustomers, formatDate, humanize,
  percent, utcParts, type CustomerQuery, type CustomerSummary, type CustomerType, type RiskTier,
} from "../lib/ledgerApi";
import { paths } from "../routes";
import { ApiErrorNote, CursorPager, IdSearch, LEDGER_PAGE_SIZE, NotYet, notYetCard } from "./LedgerParts";
import { Distribution, Facts, Note } from "./OpsParts";
import { FilterSelect, StatCards, type StatCard } from "./QueueParts";
import { useApi, useCursorPages, useUrlSearch, type Load } from "./useLedger";

const C = "Customer risk directory";
const TIER_COLOR: Record<RiskTier, string> = { high: "var(--critical)", medium: "var(--medium)", low: "var(--good)" };
const NO_KYC = "KYC workflow is not built yet";

export function toCustomerQuery(f: { tier: string; type: string; q: string }): CustomerQuery {
  return {
    riskTier: f.tier === "All" ? undefined : [codeOf(f.tier) as RiskTier],
    customerType: f.type === "All" ? undefined : [codeOf(f.type) as CustomerType],
    q: f.q || undefined,
  };
}

/** Tier counts in display order (high first), missing tiers as 0. */
export function tierParts(byTier: Record<string, number>) {
  return [...RISK_TIERS].reverse().map((t) => ({ label: humanize(t), count: byTier[t] ?? 0, color: TIER_COLOR[t] }));
}

function summaryCards(s: Load<CustomerSummary>): StatCard[] {
  const ok = s.status === "ok" ? s.data : null;
  const pending = s.status === "loading" ? "Loading" : "Unavailable";
  const high = ok?.by_risk_tier.high ?? 0;
  const types = ok ? CUSTOMER_TYPES.map((t) => `${(ok.by_type[t] ?? 0).toLocaleString("en-US")} ${customerTypeLabel(t)}`).join(" · ") : "";
  return [
    { label: "Customers", value: ok ? ok.count.toLocaleString("en-US") : pending, note: ok ? "In the ledger" : "", noteTone: "accent", sub: types, icon: <Users size={13} />, tone: "teal" },
    { label: "High-risk tier", value: ok ? high.toLocaleString("en-US") : pending, note: ok ? `${percent(high, ok.count)} of customers` : "", noteTone: "bad", sub: "Profile tier at onboarding", icon: <ShieldAlert size={13} />, tone: "red" },
    notYetCard("KYC reviews due", NO_KYC, <FileClock size={13} />, "amber"),
    notYetCard("Pending evidence", NO_KYC, <ClipboardCheck size={13} />, "blue"),
    notYetCard("KYC completion", NO_KYC, <UserCheck size={13} />, "teal"),
  ];
}

export function CustomersPage() {
  const [tier, setTier] = useState("All");
  const [type, setType] = useState("All");
  const [q, setQ] = useUrlSearch();
  const [focusId, setFocusId] = useState<string | null>(null);

  const query = toCustomerQuery({ tier, type, q });
  const qKey = JSON.stringify(query);
  const summary = useApi(qKey, (signal) => fetchCustomerSummary(query, signal));
  const pages = useCursorPages(qKey, LEDGER_PAGE_SIZE, (cursor, signal) => fetchCustomers(query, { limit: LEDGER_PAGE_SIZE, cursor }, signal));
  const f = pages.items.find((x) => x.customer_id === focusId) ?? null;
  const total = summary.status === "ok" ? summary.data.count : null;
  const narrowed = tier !== "All" || type !== "All" || q !== "";

  return (
    <>
      <StatCards label="Customer metrics" cards={summaryCards(summary)} />

      <section className="card table-card" aria-label={C}>
        <div className="card-head">
          <div>
            <h2>{C} {total !== null && <span className="pill teal">{total.toLocaleString("en-US")} customers</span>}</h2>
            <p className="card-sub">Ledger customers from Postgres · Ranked by profile risk tier · Linked activity from the ledger</p>
          </div>
        </div>
        <div className="toolbar">
          <IdSearch label="Search customers" placeholder="Customer or account ID, then Enter" value={q} onSearch={setQ} />
          <FilterSelect label="Risk tier" value={tier} options={RISK_TIERS.map(humanize)} onChange={setTier} />
          <FilterSelect label="Type" value={type} options={CUSTOMER_TYPES.map(customerTypeLabel)} onChange={setType} />
        </div>
        {pages.load.status === "error" && <ApiErrorNote error={pages.load.error} />}
        <div className="table-scroll">
          <table>
            <thead><tr>
              <th>Customer</th><th aria-sort="descending">Risk tier ↓</th><th>KYC status</th><th>Last review</th><th>Linked activity</th><th>Owner</th><th className="right">Action</th>
            </tr></thead>
            <tbody>
              {pages.items.map((x) => (
                <tr key={x.customer_id} className={x.customer_id === focusId ? "featured" : undefined}>
                  <td><div className="entity-name">{x.customer_id}</div><div className="entity-meta">{customerTypeLabel(x.customer_type)} · {humanize(x.business_unit)}</div></td>
                  <td><span className={`score ${x.risk_tier}`}><b>{humanize(x.risk_tier)}</b></span></td>
                  <td><NotYet why={NO_KYC} /></td>
                  <td><NotYet why={NO_KYC} /></td>
                  <td>
                    <div>{x.account_count} accounts · {x.tx_count.toLocaleString("en-US")} transactions</div>
                    <div className="entity-meta">{x.last_tx_ts ? `Last ${utcParts(x.last_tx_ts)[0]}` : "No transactions"}</div>
                  </td>
                  <td><NotYet why="Case assignment is not built yet" /></td>
                  <td className="right"><button className="btn small" onClick={() => setFocusId(x.customer_id)}>View</button></td>
                </tr>
              ))}
              {pages.load.status === "loading" && <tr><td colSpan={7} className="empty">Loading customers</td></tr>}
              {pages.load.status === "ok" && pages.items.length === 0 && <tr><td colSpan={7} className="empty">No customers match these filters</td></tr>}
            </tbody>
          </table>
        </div>
        <CursorPager start={pages.start} end={pages.end} total={total} noun="customers" pageSize={LEDGER_PAGE_SIZE}
          hasPrev={pages.hasPrev} hasNext={pages.hasNext} onPrev={pages.prev} onNext={pages.next} />
      </section>

      {f && (
        <section className="grid-2">
          <div className="card" role="region" aria-label="Selected customer">
            <div className="card-head"><h2>Selected customer <span className="accent">{f.customer_id}</span> <span className={`score ${f.risk_tier}`}><b>{humanize(f.risk_tier)} tier</b></span></h2></div>
            <Facts cols={3} items={[
              ["Type", customerTypeLabel(f.customer_type)], ["Business unit", humanize(f.business_unit)],
              ["Industry", f.industry ? humanize(f.industry) : "None recorded"], ["Income band", humanize(f.income_band)],
              ["Customer since", formatDate(f.onboard_date)], ["Closed", f.close_date ? formatDate(f.close_date) : "Open"],
              ["Home branch", String(f.home_branch)], ["Accounts", String(f.account_count)],
              ["Transactions", f.tx_count.toLocaleString("en-US")],
            ]} />
            <div className="table-actions spaced">
              <Link className="btn primary" to={`${paths.transactions}?customer=${f.customer_id}`}>View transactions</Link>
            </div>
          </div>
          <div className="card" role="region" aria-label="Linked records">
            <h2>Linked records</h2>
            <Note tone="info">Alerts and cases are produced by the detection pipeline, which is not built yet, so no records link to this customer.</Note>
          </div>
        </section>
      )}

      <section className="grid-3 even">
        <div className="card" role="region" aria-label="Portfolio risk distribution">
          <div className="card-head"><div><h2>Portfolio risk distribution</h2>
            <p className="card-sub">{total === null ? "Loading" : `${total.toLocaleString("en-US")} ${narrowed ? "matching customers" : "customers"}`}</p></div></div>
          {summary.status === "ok" && summary.data.count > 0 && <Distribution parts={tierParts(summary.data.by_risk_tier)} total={summary.data.count} />}
          {summary.status === "error" && <ApiErrorNote error={summary.error} />}
          <p className="foot-note">Profile risk tiers assigned at onboarding. Model risk scores are not available yet.</p>
        </div>
        <div className="card" role="region" aria-label="Review priorities">
          <h2>Review priorities</h2>
          <Note tone="info">Review due dates come from the KYC workflow, which is not built yet.</Note>
        </div>
        <div className="card" role="region" aria-label="Recent customer activity">
          <h2>Recent customer activity</h2>
          <Note tone="info">The analyst activity log is not built yet.</Note>
        </div>
      </section>
    </>
  );
}
