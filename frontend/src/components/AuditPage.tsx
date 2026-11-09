// The audit log, from the API (/v1/audit*). Events are written by the
// backend (sign-ins, sign-outs, revocations, access denials, user creation)
// into an append-only, hash-chained table; this page only reads them.
import { useState } from "react";
import { ArrowRight, Search, ShieldCheck, ShieldX } from "lucide-react";
import {
  AUDIT_ACTIONS, AUDIT_RESULTS, actionCode, actionLabel, detailLines, fetchAuditEvents, resultCode, resultLabel,
  shortHash, verifyAuditChain, type AuditEvent, type AuditQuery, type ChainReport,
} from "../lib/auditApi";
import { LedgerApiError, utcParts } from "../lib/ledgerApi";
import { auditPath } from "../routes";
import { ApiErrorNote, CursorPager, FilterChip, LEDGER_PAGE_SIZE, NotYet } from "./LedgerParts";
import { Facts, More, Note } from "./OpsParts";
import { FilterSelect, StatusPill } from "./QueueParts";
import { useApi, useCursorPages } from "./useLedger";

const A = "Chronological review";
const ACTION_OPTIONS = AUDIT_ACTIONS.map(actionLabel);
const RESULT_OPTIONS = AUDIT_RESULTS.map(resultLabel);

const actorOf = (e: AuditEvent) => e.actor_username ?? "Anonymous";

export function AuditPage() {
  const [action, setAction] = useState("All");
  const [result, setResult] = useState("All");
  const [actor, setActor] = useState("");
  const [actorDraft, setActorDraft] = useState("");
  const [selected, setSelected] = useState<string | null>(null);

  const q: AuditQuery = {
    action: action === "All" ? undefined : [actionCode(action)],
    result: result === "All" ? undefined : resultCode(result),
    actor: actor || undefined,
  };
  const pages = useCursorPages(`audit|${action}|${result}|${actor}`, LEDGER_PAGE_SIZE,
    (cursor, signal) => fetchAuditEvents(q, { limit: LEDGER_PAGE_SIZE, cursor }, signal));
  const focus = pages.items.find((e) => e.event_id === selected) ?? null;

  return (
    <>
      <section className="card table-card" aria-label={A}>
        <div className="card-head">
          <div>
            <h2>{A}</h2>
            <p className="card-sub">Every sign-in, sign-out, session revocation and access denial, most recent first.</p>
          </div>
          <span className="pill teal"><ShieldCheck size={11} />Append-only</span>
        </div>
        <div className="toolbar">
          <form className="search grow" role="search" onSubmit={(e) => { e.preventDefault(); setActor(actorDraft.trim()); }}>
            <Search size={14} />
            <input placeholder="Actor username, then Enter" aria-label="Filter by actor" value={actorDraft}
              onChange={(e) => { setActorDraft(e.target.value); if (e.target.value === "") setActor(""); }} />
          </form>
          <FilterSelect label="Action" value={action} options={ACTION_OPTIONS} onChange={setAction} />
          <FilterSelect label="Result" value={result} options={RESULT_OPTIONS} onChange={setResult} />
          {actor && <FilterChip onClear={() => { setActor(""); setActorDraft(""); }}>Actor: {actor}</FilterChip>}
        </div>
        {pages.load.status === "error" && <ApiErrorNote error={pages.load.error} />}
        <div className="table-scroll">
          <table aria-busy={pages.load.status === "loading"}>
            <thead><tr><th aria-sort="descending">Time · UTC</th><th>Actor</th><th>Action</th><th>Target</th><th>Result</th><th>Source</th></tr></thead>
            <tbody>
              {pages.items.map((e) => {
                const [day, time] = utcParts(e.occurred_at);
                return (
                  <tr key={e.event_id} className={focus?.event_id === e.event_id ? "featured clickable" : "clickable"}
                    onClick={() => setSelected(e.event_id)} aria-selected={focus?.event_id === e.event_id}>
                    <td><div>{time}</div><div className="entity-meta">{day}</div></td>
                    <td><div className="entity-name">{actorOf(e)}</div><div className="entity-meta">{e.actor_user_id ? `User ${e.actor_user_id}` : "Not signed in"}</div></td>
                    <td><div>{actionLabel(e.action)}</div><div className="entity-meta">{e.action}</div></td>
                    <td><div className="id-cell">{e.target ?? "None"}</div></td>
                    <td><StatusPill status={resultLabel(e.result)} /></td>
                    <td><div>{e.ip ?? "Not recorded"}</div><div className="entity-meta">#{e.event_id}</div></td>
                  </tr>
                );
              })}
              {pages.load.status === "ok" && pages.items.length === 0 && <tr><td colSpan={6} className="empty">No events match these filters</td></tr>}
            </tbody>
          </table>
        </div>
        <CursorPager start={pages.start} end={pages.end} total={null} noun="events · Newest first" pageSize={LEDGER_PAGE_SIZE}
          hasPrev={pages.hasPrev} hasNext={pages.hasNext} onPrev={pages.prev} onNext={pages.next} />
      </section>

      {focus && <Evidence e={focus} />}

      <section className="grid-3 even">
        <ChainCard />
        <Denials onReview={() => { setResult(resultLabel("denied")); setAction("All"); }} />
        <div className="card" role="region" aria-label="Retention & evidence controls">
          <div className="card-head"><div><h2>Retention &amp; evidence controls</h2><p className="card-sub">Audit policy</p></div></div>
          <dl className="kv">
            <div><dt>Retention period</dt><dd><NotYet why="No retention policy is enforced yet: events are kept indefinitely." /></dd></div>
            <div><dt>Signed exports</dt><dd><NotYet why="Exports are not built yet." /></dd></div>
          </dl>
          <Note>Rows cannot be updated or deleted: a database trigger rejects both, and each row carries the hash of the one before it.</Note>
        </div>
      </section>
    </>
  );
}

function Evidence({ e }: { e: AuditEvent }) {
  const details = detailLines(e.details);
  return (
    <section className="card" role="region" aria-label="Evidence panel">
      <div className="card-head">
        <div><h2>Evidence panel</h2><p className="card-sub">The selected event as stored, with its place in the hash chain.</p></div>
        <More to={auditPath(e.event_id)}>Open event</More>
      </div>
      <h2 className="sub-head">{actionLabel(e.action)} <StatusPill status={resultLabel(e.result)} /></h2>
      <Facts cols={4} items={[
        ["Performed by", actorOf(e)], ["Timestamp · UTC", utcParts(e.occurred_at).join(" · ")],
        ["Source IP", e.ip ?? "Not recorded"], ["Target", e.target ?? "None"],
      ]} />
      <Facts cols={1} items={[["Client", e.user_agent ?? "Not recorded"]]} />
      {details.length > 0 && <Facts cols={1} items={[["Details", details.join(" · ")]]} />}
      {e.result === "denied" && <Note tone="warn">The request was refused before any data was returned.</Note>}
      <Facts items={[["Row hash · SHA-256", <code key="r" title={e.row_hash}>{shortHash(e.row_hash)}</code>],
        ["Previous hash", <code key="p" title={e.prev_hash}>{shortHash(e.prev_hash)}</code>]]} />
    </section>
  );
}

function ChainCard() {
  const [report, setReport] = useState<ChainReport | null>(null);
  const [error, setError] = useState<LedgerApiError | null>(null);
  const [busy, setBusy] = useState(false);
  const run = async () => {
    setBusy(true);
    setError(null);
    try {
      setReport(await verifyAuditChain());
    } catch (e) {
      setReport(null);
      setError(e instanceof LedgerApiError ? e : new LedgerApiError(0, String(e)));
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="card" role="region" aria-label="Hash chain">
      <div className="card-head"><div><h2>Hash chain</h2><p className="card-sub">Recompute every row hash from event 1</p></div></div>
      {error && <ApiErrorNote error={error} />}
      {report && (report.ok
        ? <Note tone="good">Chain intact · {report.checked.toLocaleString("en-US")} events checked{report.head_hash && <> · head <code title={report.head_hash}>{shortHash(report.head_hash)}</code></>}</Note>
        : <div role="alert"><Note tone="warn">Chain broken at event {report.first_bad_event_id}: {report.reason}</Note></div>)}
      {!report && !error && <p className="card-sub">Not checked in this view yet.</p>}
      <button className="btn" disabled={busy} onClick={() => void run()}>{busy ? "Verifying" : "Verify hash chain"}</button>
      <p className="card-sub">This catches any edited, inserted or removed row except the newest ones: rows cut off the end leave a shorter, still valid chain.</p>
    </div>
  );
}

function Denials({ onReview }: { onReview: () => void }) {
  const load = useApi("audit|denials", (signal) => fetchAuditEvents({ result: "denied" }, { limit: 5 }, signal));
  return (
    <div className="card" role="region" aria-label="Access review">
      <div className="card-head"><div><h2>Access review</h2><p className="card-sub">Most recent access denials</p></div>
        <button className="link" onClick={onReview}>Review events <ArrowRight size={12} /></button></div>
      {load.status === "error" && <ApiErrorNote error={load.error} />}
      {load.status === "ok" && (load.data.items.length === 0 ? <p className="card-sub">No access denials recorded.</p> : (
        <ul className="activity" aria-label="Recent denials">
          {load.data.items.map((e) => (
            <li key={e.event_id}><span className="act-icon escalate"><ShieldX size={12} /></span>
              <div style={{ flex: 1 }}><div className="act-title">{actorOf(e)} · {e.target ?? "unknown resource"}</div>
                <div className="act-sub">{detailLines(e.details).join(" · ") || "No details"}</div></div>
              <span className="act-sub">{utcParts(e.occurred_at).join(" ")}</span></li>
          ))}
        </ul>
      ))}
    </div>
  );
}
