// Transactions, read from the ledger API (/v1/transactions). Everything shown
// is a real ledger value; what the backend does not produce yet (risk scores,
// alert status, screening) says "Not available yet" instead of a mock number.
import { useState } from "react";
import { Activity, AlertTriangle, ArrowDownUp, Flag, Globe, Network, ShieldCheck } from "lucide-react";
import { Link, useSearchParams } from "react-router-dom";
import {
  CHANNELS, DIRECTIONS, codeOf, customerTypeLabel, fetchTransactionSummary, fetchTransactions, formatCents,
  formatCompactCents, humanize, percent, utcParts, type Channel, type Direction, type LedgerTransaction, type TransactionQuery,
  type TransactionSummary,
} from "../lib/ledgerApi";
import { paths } from "../routes";
import { ApiErrorNote, CursorPager, FilterChip, IdSearch, LEDGER_PAGE_SIZE, NotYet, notYetCard } from "./LedgerParts";
import { Facts, MoreFilters, Note } from "./OpsParts";
import { FilterSelect, StatCards, type StatCard } from "./QueueParts";
import { useApi, useCursorPages, useUrlSearch, type Load } from "./useLedger";

const T = "Transaction monitoring";
const NO_SCORES = "Risk scores come from the detection model, which is not built yet";

/** Toolbar state (display labels, "All" = no filter) to the API query. */
export function toQuery(f: { channel: string; direction: string; corridor: string; q: string; customerId: string | null }): TransactionQuery {
  return {
    channel: f.channel === "All" ? undefined : [codeOf(f.channel) as Channel],
    direction: f.direction === "All" ? undefined : (codeOf(f.direction) as Direction),
    crossBorder: f.corridor === "All" ? undefined : f.corridor === "Cross-border",
    customerId: f.customerId ?? undefined,
    q: f.q || undefined,
  };
}

function summaryCards(s: Load<TransactionSummary>): StatCard[] {
  const live = (label: string, icon: StatCard["icon"], tone: StatCard["tone"], pick: (x: TransactionSummary) => Omit<StatCard, "label" | "icon" | "tone">): StatCard =>
    s.status === "ok" ? { label, icon, tone, ...pick(s.data) }
      : { label, icon, tone, value: s.status === "loading" ? "Loading" : "Unavailable", note: "", noteTone: "accent", sub: "" };
  const span = (x: TransactionSummary) => (x.first_ts && x.last_ts ? `${utcParts(x.first_ts)[0]} to ${utcParts(x.last_ts)[0]}` : "No transactions");
  return [
    live("Transaction volume", <Activity size={13} />, "teal", (x) => ({
      value: formatCompactCents(x.volume_cents), note: span(x), noteTone: "accent", sub: `${x.count.toLocaleString("en-US")} transactions`,
    })),
    notYetCard("Flagged transactions", "Needs the alert pipeline", <Flag size={13} />, "amber"),
    notYetCard("High-risk transactions", "Needs model risk scores", <AlertTriangle size={13} />, "red"),
    live("Cross-border volume", <Globe size={13} />, "blue", (x) => ({
      value: formatCompactCents(x.cross_border_volume_cents), note: `${percent(x.cross_border_volume_cents, x.volume_cents)} of volume`,
      noteTone: "accent", sub: `${x.cross_border_count.toLocaleString("en-US")} transactions`,
    })),
    notYetCard("Screening coverage", "Needs sanctions screening", <ShieldCheck size={13} />, "teal"),
  ];
}

/** One sentence describing a ledger row, from its own fields only. */
export function narrative(x: LedgerTransaction): string {
  const amount = formatCents(x.amount_cents, x.currency);
  const via = humanize(x.channel).toLowerCase();
  const where = x.cross_border ? `cross-border, ${x.origin_country} to ${x.destination_country}` : `domestic, ${x.origin_country}`;
  const other = `${x.counterparty_internal ? "internal" : "external"} account ${x.counterparty_account_id}`;
  const verb = x.direction === "inbound" ? `received ${amount} from` : x.direction === "outbound" ? `sent ${amount} to` : `moved ${amount} to`;
  return `Customer ${x.customer_id} (${customerTypeLabel(x.customer_type)}) ${verb} ${other} by ${via} (${where}) on ${utcParts(x.ts).join(" ")} UTC.`;
}

export function TransactionsPage() {
  const [params, setParams] = useSearchParams();
  const customerId = params.get("customer");
  const [channel, setChannel] = useState("All");
  const [direction, setDirection] = useState("All");
  const [corridor, setCorridor] = useState("All");
  const [q, setQ] = useUrlSearch();
  const [order, setOrder] = useState<"newest" | "oldest">("newest");
  const [focusId, setFocusId] = useState<string | null>(null);

  const query = toQuery({ channel, direction, corridor, q, customerId });
  const qKey = JSON.stringify(query);
  const summary = useApi(qKey, (signal) => fetchTransactionSummary(query, signal));
  const pages = useCursorPages(`${qKey}|${order}`, LEDGER_PAGE_SIZE,
    (cursor, signal) => fetchTransactions(query, order, { limit: LEDGER_PAGE_SIZE, cursor }, signal));
  const f = pages.items.find((x) => x.tx_id === focusId) ?? null;
  const total = summary.status === "ok" ? summary.data.count : null;
  const clearCustomer = () => { params.delete("customer"); setParams(params); };

  return (
    <>
      <StatCards label="Transaction metrics" cards={summaryCards(summary)} />

      <section className="card table-card" aria-label={T}>
        <div className="card-head">
          <div>
            <h2>{T} {total !== null && <span className="pill teal">{total.toLocaleString("en-US")} transactions</span>}</h2>
            <p className="card-sub">Ledger records from Postgres · Amounts in the transaction currency · All times UTC</p>
          </div>
          <div className="table-actions">
            <Link className="btn primary" to={paths.analytics}><Network size={13} />View linked activity</Link>
          </div>
        </div>
        <div className="toolbar">
          <IdSearch label="Search transactions" placeholder="Transaction, account or customer ID, then Enter" value={q} onSearch={setQ} />
          <FilterSelect label="Channel" value={channel} options={CHANNELS.map(humanize)} onChange={setChannel} />
          <FilterSelect label="Direction" value={direction} options={DIRECTIONS.map(humanize)} onChange={setDirection} />
          <MoreFilters options={{ Corridor: ["Cross-border", "Domestic"] }} values={{ Corridor: corridor }} onChange={(_, v) => setCorridor(v)} />
          <button className="btn sort" onClick={() => setOrder(order === "newest" ? "oldest" : "newest")}>
            <ArrowDownUp size={13} />Date: {order === "newest" ? "Newest first" : "Oldest first"}
          </button>
          {customerId && <FilterChip onClear={clearCustomer}>Customer {customerId}</FilterChip>}
        </div>
        {pages.load.status === "error" && <ApiErrorNote error={pages.load.error} />}
        <div className="table-scroll">
          <table>
            <thead><tr>
              <th>Transaction ID</th><th>Customer</th><th>Counterparty / corridor</th><th className="right">Amount</th>
              <th>Channel</th><th>Score</th><th aria-sort={order === "newest" ? "descending" : "ascending"}>Date {order === "newest" ? "↓" : "↑"} · UTC</th><th>Status</th><th className="right">Action</th>
            </tr></thead>
            <tbody>
              {pages.items.map((x) => {
                const [day, time] = utcParts(x.ts);
                return (
                  <tr key={x.tx_id} className={x.tx_id === focusId ? "featured" : undefined}>
                    <td><div className="id-cell">{x.tx_id}</div><div className="entity-meta">Account {x.account_id}</div></td>
                    <td><div className="entity-name">{x.customer_id}</div><div className="entity-meta">{customerTypeLabel(x.customer_type)}</div></td>
                    <td><div>{x.counterparty_account_id}</div><div className="entity-meta">{x.cross_border ? `${x.origin_country} → ${x.destination_country}` : `Domestic · ${x.origin_country}`}</div></td>
                    <td className="right num"><div>{formatCents(x.amount_cents, x.currency)}</div><div className="entity-meta">{x.currency}</div></td>
                    <td><div>{humanize(x.channel)}</div><div className="entity-meta">{humanize(x.direction)}</div></td>
                    <td><NotYet why={NO_SCORES} /></td>
                    <td><div>{day}</div><div className="entity-meta">{time}</div></td>
                    <td><NotYet why="Alert status comes from the alert pipeline, which is not built yet" /></td>
                    <td className="right"><button className="btn small" onClick={() => setFocusId(x.tx_id)}>View</button></td>
                  </tr>
                );
              })}
              {pages.load.status === "loading" && <tr><td colSpan={9} className="empty">Loading transactions</td></tr>}
              {pages.load.status === "ok" && pages.items.length === 0 && <tr><td colSpan={9} className="empty">No transactions match these filters</td></tr>}
            </tbody>
          </table>
        </div>
        <CursorPager start={pages.start} end={pages.end} total={total} noun="transactions" pageSize={LEDGER_PAGE_SIZE}
          hasPrev={pages.hasPrev} hasNext={pages.hasNext} onPrev={pages.prev} onNext={pages.next} />
      </section>

      {f && (
        <section className="grid-2">
          <div className="card" role="region" aria-label="Selected transaction snapshot">
            <div className="card-head">
              <h2>Selected transaction snapshot <span className="accent">{f.tx_id}</span> <NotYet why={NO_SCORES} /></h2>
            </div>
            <p className="narrative">{narrative(f)}</p>
            <Facts items={[
              ["Amount", formatCents(f.amount_cents, f.currency)], ["Channel", humanize(f.channel)], ["Direction", humanize(f.direction)],
              ["Account", f.account_id], ["Counterparty", `${f.counterparty_account_id} (${humanize(f.counterparty_account_type)})`],
              ["Corridor", f.cross_border ? `${f.origin_country} → ${f.destination_country}` : `Domestic · ${f.origin_country}`],
            ]} />
          </div>
          <div className="card" role="region" aria-label="Recommended next step">
            <h2>Recommended next step</h2>
            <Note tone="info">Recommendations, linked alerts and cases come from the detection pipeline, which is not built yet. This is the raw ledger record.</Note>
            <div className="table-actions spaced">
              <button className="btn" onClick={() => { params.set("customer", f.customer_id); setParams(params); setFocusId(null); }}>
                All transactions for customer {f.customer_id}
              </button>
            </div>
          </div>
        </section>
      )}
    </>
  );
}
