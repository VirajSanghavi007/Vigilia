import type { ReactNode } from "react";
import { ArrowRight, ChevronLeft } from "lucide-react";
import { Link, useNavigate, useParams } from "react-router-dom";
import type { Case } from "../data/types";
import { audit, reports, rules } from "../data/ops";
import { getAlertQueue, getCases } from "../data/queue";
import { filingStep, stepState } from "../lib/ops";
import { caseFor } from "../lib/queue";
import { alertsForCase, alertsForRule, eventsFor, findById, reportsForCase } from "../lib/records";
import { actionLabel, detailLines, fetchAuditEvent, isAuditId, resultLabel } from "../lib/auditApi";
import { canUseDemoAlerts, fetchAlert, isApiAlertId, toCase, toQueueAlert, type AlertDetail, type QueueAlertRow } from "../lib/alertsApi";
import { formatCents, humanize, utcParts } from "../lib/ledgerApi";
import { alertPath, auditPath, casePath, paths, recordPath, rulePath } from "../routes";
import { useSession } from "../lib/session";
import { ApiErrorNote } from "./LedgerParts";
import { useApi } from "./useLedger";
import { useLedgerNow } from "./LedgerMeta";
import { Header } from "./Header";
import { Facts, Note } from "./OpsParts";
import { AlertLoadNotice, AlertNote, Assignee, SeverityPill, StatusPill, useAlertEdits } from "./QueueParts";

interface Shell { title: string; subtitle: string; pill: string; pillTone?: "red" | "teal"; back: [string, string]; children: ReactNode; refreshedMinsAgo: number }

function DetailShell({ title, subtitle, pill, pillTone, back: [to, label], children, refreshedMinsAgo }: Shell) {
  return (
    <>
      <Link className="link back" to={to}><ChevronLeft size={13} />Back to {label}</Link>
      <Header title={title} subtitle={subtitle} pill={pill} pillTone={pillTone} refreshedMinsAgo={refreshedMinsAgo} />
      {children}
    </>
  );
}

function NotFound({ noun, id, back, refreshedMinsAgo }: { noun: string; id?: string; back: [string, string]; refreshedMinsAgo: number }) {
  return (
    <DetailShell title={`${noun} not found`} subtitle={`No ${noun.toLowerCase()} with ID ${id ?? ""} exists in this workspace`} pill="Not found" back={back} refreshedMinsAgo={refreshedMinsAgo}>
      <div className="card" role="region" aria-label="Record not found">
        <p className="narrative">The link may be out of date, or the record may have been archived. Search the list it came from instead.</p>
        <div className="table-actions"><Link className="btn primary" to={back[0]}>Open {back[1]}</Link></div>
      </div>
    </DetailShell>
  );
}

/** A record id as a link when it has a page, plain text otherwise. */
export function RecordLink({ id }: { id: string }) {
  const to = recordPath(id);
  return to ? <Link className="id-cell" to={to}>{id}</Link> : <span>{id}</span>;
}

/** Linked-record list: one row per item, each row a link. */
function Linked({ title, empty, items }: { title: string; empty: string; items: { id: string; label: string; meta: ReactNode }[] }) {
  return (
    <div className="card" role="region" aria-label={title}>
      <h2>{title}</h2>
      {items.length === 0 ? <p className="card-sub">{empty}</p> : (
        <ul className="checklist">
          {items.map((x) => (
            <li key={x.id}><span><RecordLink id={x.id} /><span className="card-sub">{x.label}</span></span><span className="right-meta">{x.meta}</span></li>
          ))}
        </ul>
      )}
    </div>
  );
}

const eventItems = (id: string) => eventsFor(audit.rows, id).map((e) => ({ id: e.id, label: `${e.action} · ${e.actor}`, meta: e.time }));
const alertsBack: [string, string] = [paths.alerts, "Alert queue"];
const casesBack: [string, string] = [paths.cases, "Cases"];
const rulesBack: [string, string] = [paths.rules, "Rules & models"];
const reportsBack: [string, string] = [paths.reports, "Reports"];
const auditBack: [string, string] = [paths.audit, "Audit log"];

export function AlertDetailPage({ refreshedMinsAgo }: { refreshedMinsAgo: number }) {
  const { id } = useParams();
  if (isApiAlertId(id)) return <ApiAlertRecord key={id} id={id} />;
  return <DemoAlertDetail id={id} refreshedMinsAgo={refreshedMinsAgo} />;
}

function DemoAlertDetail({ id, refreshedMinsAgo }: { id?: string; refreshedMinsAgo: number }) {
  const a = findById(getAlertQueue().alerts, id);
  if (!a) return <NotFound noun="Alert" id={id} back={alertsBack} refreshedMinsAgo={refreshedMinsAgo} />;
  const ruleId = a.rule.split(" · ")[0];
  const c = caseFor(getCases().cases, a.entityId);
  return (
    <DetailShell title={`Alert ${a.id}`} subtitle={`${a.entity} · ${a.typology}`} pill={`${a.severity} · score ${a.score}`} back={alertsBack} refreshedMinsAgo={refreshedMinsAgo}>
      <AlertLoadNotice noun="alerts" demo />
      <section className="grid-2">
        <AlertFacts alert={a} ruleId={ruleId} />
        <Linked title="Linked case" empty="No case is open for this customer yet." items={c ? [{ id: c.id, label: `${c.type} · ${c.status}`, meta: c.due }] : []} />
      </section>
      <Linked title="Audit trail" empty="No audited actions on this alert yet." items={eventItems(a.id)} />
    </DetailShell>
  );
}

export function CaseDetailPage({ refreshedMinsAgo }: { refreshedMinsAgo: number }) {
  const { id } = useParams();
  if (isApiAlertId(id)) return <ApiAlertRecord key={`case/${id}`} id={id} caseView />;
  return <DemoCaseDetail id={id} refreshedMinsAgo={refreshedMinsAgo} />;
}

function DemoCaseDetail({ id, refreshedMinsAgo }: { id?: string; refreshedMinsAgo: number }) {
  const c = findById(getCases().cases, id);
  if (!c) return <NotFound noun="Case" id={id} back={casesBack} refreshedMinsAgo={refreshedMinsAgo} />;
  const alerts = alertsForCase(getAlertQueue().alerts, c);
  return (
    <DetailShell title={`Case ${c.id}`} subtitle={`${c.entity} · ${c.type}`} pill={c.overdue ? "Overdue" : `${c.priority} priority`} pillTone={c.overdue ? "red" : "teal"} back={casesBack} refreshedMinsAgo={refreshedMinsAgo}>
      <AlertLoadNotice noun="cases" demo />
      <CaseFacts item={c} />
      <section className="grid-3 even">
        <Linked title="Open alerts" empty="No open alerts on this customer." items={alerts.map((a) => ({ id: a.id, label: a.typology, meta: <SeverityPill level={a.severity} /> }))} />
        <Linked title="Regulatory filings" empty="No SAR or CTR filed from this case." items={reportsForCase(reports.rows, c.id).map((r) => ({ id: r.id, label: r.subject, meta: <StatusPill status={r.status} /> }))} />
        <Linked title="Audit trail" empty="No audited actions on this case yet." items={eventItems(c.id)} />
      </section>
    </DetailShell>
  );
}

function AlertFacts({ alert: a, ruleId, children }: { alert: QueueAlertRow; ruleId?: string; children?: ReactNode }) {
  return (
    <div className="card" role="region" aria-label="Alert summary">
      <h2>Alert summary <SeverityPill level={a.severity} /> <StatusPill status={a.status} /></h2>
      <p className="narrative">{a.narrative}</p>
      <Facts items={[
        ["Customer", `${a.entity} · ${a.entityId}`], ["Entity", a.entityType],
        ["Triggered rule", ruleId ? <Link className="id-cell" to={rulePath(ruleId)}>{a.rule}</Link> : a.rule],
        ["Amount", `$${a.amount.toLocaleString("en-US")}`], ["Transactions", a.txCount], ["Detected · UTC", a.detected],
        ["SLA", <span className={a.slaBreached ? "bad" : undefined}>{a.sla}</span>], ["Assignee", <Assignee name={a.assignee} />],
        ...(ruleId ? [["Customer risk", a.customerRisk] as [string, string]] : []),
      ]} />
      <Note tone={a.slaBreached ? "warn" : "info"}>{a.nextStep}</Note>
      {children}
    </div>
  );
}

function CaseFacts({ item: c, children }: { item: Case; children?: ReactNode }) {
  return (
    <div className="card" role="region" aria-label="Case summary">
      <h2>Case summary <SeverityPill level={c.priority} /> <StatusPill status={c.status} /></h2>
      <p className="narrative">{c.typeSub}. {c.alerts} linked alert{c.alerts === 1 ? "" : "s"}.</p>
      <Facts items={[
        ["Customer", `${c.entity} · ${c.entityId}`], ["Entity", c.entityType], ["Opened", c.opened.replace(/^Opened /, "")],
        ["Investigator", <Assignee name={c.investigator} />], ["Due · UTC", c.due],
        ["Deadline", <span className={c.overdue ? "bad" : undefined}>{c.dueNote}</span>],
      ]} />
      {children}
    </div>
  );
}

function ApiAlertRecord({ id, caseView = false }: { id: string; caseView?: boolean }) {
  const load = useApi(id, (signal) => fetchAlert(id, signal));
  const noun = caseView ? "Case" : "Alert";
  const back = caseView ? casesBack : alertsBack;

  if (load.status === "error" && load.error.status === 404) {
    return <NotFound noun={noun} id={id} back={back} refreshedMinsAgo={0} />;
  }
  if (load.status === "error" && canUseDemoAlerts(load.error)) {
    const examples = caseView ? getCases().cases.map((c) => ({ id: c.id, entity: c.entity })) : getAlertQueue().alerts;
    const path = caseView ? casePath : alertPath;
    return (
      <DetailShell title={`${noun} ${id}`} subtitle={`Live ${noun.toLowerCase()} unavailable`} pill="Unavailable" back={back} refreshedMinsAgo={0}>
        <AlertLoadNotice load={load} noun={caseView ? "cases" : "alerts"} demo />
        <section className="card" aria-label={`Demo ${caseView ? "cases" : "alerts"}`}>
          <ul className="checklist">
            {examples.slice(0, 3).map((example) => (
              <li key={example.id}><Link className="id-cell" to={path(example.id)}>{example.id} · {example.entity}</Link></li>
            ))}
          </ul>
        </section>
      </DetailShell>
    );
  }
  if (load.status !== "ok") return (
    <DetailShell title={`${noun} ${id}`} subtitle={back[1]} pill={load.status === "error" ? "Unavailable" : "Loading"} back={back} refreshedMinsAgo={0}>
      <AlertLoadNotice load={load} noun={noun.toLowerCase()} demo={false} />
    </DetailShell>
  );
  return <LiveAlertRecord detail={load.data} caseView={caseView} />;
}

function LiveAlertRecord({ detail, caseView }: { detail: AlertDetail; caseView: boolean }) {
  const edits = useAlertEdits();
  const session = useSession();
  const navigate = useNavigate();
  const now = useLedgerNow();
  const a = toQueueAlert(edits.updated[detail.id] ?? detail, now);
  const c = toCase(edits.updated[detail.id] ?? detail, now);
  if (caseView && !c) return <NotFound noun="Case" id={a.id} back={casesBack} refreshedMinsAgo={0} />;
  const username = session.status === "signed-in" ? session.me.username : null;
  const actions = (
    <>
      {edits.error && <p className="bad" role="alert">{edits.error}</p>}
      <div className="table-actions">
        <button className="btn small" disabled={edits.busy || !username || a.assignee === username}
          onClick={() => void edits.save([a.id], { assignee: username })}>Assign to me</button>
        {!caseView && <button className="btn small" disabled={edits.busy || a.status === "Escalated" || a.status === "Closed"}
          onClick={() => void edits.save([a.id], { status: "escalated" })}>Escalate</button>}
        <button className="btn small" disabled={edits.busy || a.status === "Closed"} onClick={async () => {
          if (await edits.save([a.id], { status: "closed" }) && caseView) navigate(paths.cases);
        }}>Close</button>
        <AlertNote busy={edits.busy} onSave={(note) => edits.save([a.id], { note })} />
      </div>
    </>
  );
  return (
    <DetailShell title={`${caseView ? "Case" : "Alert"} ${a.id}`} subtitle={`${a.entity} · ${a.typology}`}
      pill={caseView && c ? (c.overdue ? "Overdue" : `${c.priority} priority`) : `${a.severity} · score ${a.score}`}
      back={caseView ? casesBack : alertsBack} refreshedMinsAgo={0}>
      <section className="grid-2">
        {caseView && c ? <CaseFacts item={c}>{actions}</CaseFacts> : <AlertFacts alert={a}>{actions}</AlertFacts>}
        <div className="card" role="region" aria-label="Related records">
          <h2>Related records</h2>
          {caseView && <p><Link className="link" to={alertPath(a.id)}>View alert {a.id}</Link></p>}
          {!caseView && c && <p><Link className="link" to={casePath(c.id)}>View case {c.id}</Link></p>}
          <p><Link className="link" to={paths.audit}>View audit log</Link></p>
        </div>
      </section>
      <div className="card table-card" role="region" aria-label="Flagged transactions">
        <div className="card-head"><h2>Flagged transactions</h2></div>
        {detail.transactions.length === 0 ? <p className="card-sub">No transaction details are available.</p> : (
          <div className="table-scroll">
            <table>
              <thead><tr><th>Transaction ID</th><th>Time · UTC</th><th>Channel</th><th className="right">Amount</th></tr></thead>
              <tbody>{detail.transactions.map((tx) => (
                <tr key={tx.tx_id}><td>{tx.tx_id}</td><td>{utcParts(tx.ts).join(" · ")}</td><td>{humanize(tx.channel)}</td><td className="right">{formatCents(tx.amount_cents, tx.currency)}</td></tr>
              ))}</tbody>
            </table>
          </div>
        )}
      </div>
    </DetailShell>
  );
}

export function RuleDetailPage({ refreshedMinsAgo }: { refreshedMinsAgo: number }) {
  const { id } = useParams();
  const r = findById(rules.rows, id);
  if (!r) return <NotFound noun="Rule" id={id} back={rulesBack} refreshedMinsAgo={refreshedMinsAgo} />;
  const d = rules.detail[r.id];
  return (
    <DetailShell title={`${r.id} · ${r.name}`} subtitle={`${r.logic} · ${r.ownerTeam}`} pill={r.status === "Active" ? "Active in production" : "Shadow testing"} pillTone="teal" back={rulesBack} refreshedMinsAgo={refreshedMinsAgo}>
      <section className="grid-2">
        <div className="card" role="region" aria-label="Detection logic">
          <h2>Detection logic</h2>
          {d && <p className="card-sub">{d.version}</p>}
          <p className="narrative">{d?.logic ?? `${r.logic}: ${r.logicSub}.`}</p>
          <Facts items={[
            ["Alerts · 30d", `${r.alerts} · ${r.alertsNote}`], ["False-positive rate", `${r.fpr}% · ${r.fprDelta}`],
            ["Owner", `${r.owner} · ${r.ownerTeam}`], ["Last updated", `${r.updated} · ${r.updatedNote}`], ...(d?.facts ?? []),
          ]} />
          {d && <Note>{d.note}</Note>}
          <Note tone="warn">Design mock figures, not evaluated detection metrics.</Note>
        </div>
        <Linked title="Open alerts from this rule" empty="No open alerts raised by this rule." items={alertsForRule(getAlertQueue().alerts, r.id).map((a) => ({ id: a.id, label: a.entity, meta: <SeverityPill level={a.severity} /> }))} />
      </section>
      <Linked title="Change history" empty="No audited changes to this rule yet." items={eventItems(r.id)} />
    </DetailShell>
  );
}

const WORKFLOW = ["Evidence", "Narrative", "Approval", "Submit"] as const;

export function ReportDetailPage({ refreshedMinsAgo }: { refreshedMinsAgo: number }) {
  const { id } = useParams();
  const r = findById(reports.rows, id);
  if (!r) return <NotFound noun="Report" id={id} back={reportsBack} refreshedMinsAgo={refreshedMinsAgo} />;
  const d = reports.detail[r.id];
  const current = filingStep(r.status);
  return (
    <DetailShell title={r.id} subtitle={`${r.subject} · ${r.type}`} pill={r.status} pillTone={r.status === "Draft" ? "red" : "teal"} back={reportsBack} refreshedMinsAgo={refreshedMinsAgo}>
      <section className="grid-2">
        <div className="card" role="region" aria-label="Filing">
          <h2>Filing <StatusPill status={r.status} /></h2>
          <ol className="stepper" aria-label="Filing steps">
            {WORKFLOW.map((s, i) => <li key={s} className={stepState(i, current)} aria-current={i === current ? "step" : undefined}><span className="step-dot" />{i + 1} {s}</li>)}
          </ol>
          {d && <p className="narrative">{d.narrative}</p>}
          <Facts items={[
            ["Source", <RecordLink key="s" id={r.ref} />], ["Prepared by", d?.preparer ?? r.preparer], ["Reviewer", d?.reviewer ?? r.reviewer ?? "Not required"],
            ["Deadline · UTC", `${r.deadline} · ${r.deadlineNote}`], ["Last updated", r.updated], ["Status note", r.note],
          ]} />
          {d && <Note tone="warn">{d.nextStep}</Note>}
        </div>
        <Linked title="Audit trail" empty="No audited actions on this filing yet." items={eventItems(r.id)} />
      </section>
    </DetailShell>
  );
}

export function AuditDetailPage({ refreshedMinsAgo }: { refreshedMinsAgo: number }) {
  const { id } = useParams();
  // Real audit events have numeric IDs. The mock alerts and cases still link
  // to demo "EVT-..." events, which keep their demo page until those pages
  // are wired to the API too.
  if (isAuditId(id)) return <ApiAuditDetail id={id} refreshedMinsAgo={refreshedMinsAgo} />;
  return <DemoAuditDetail id={id} refreshedMinsAgo={refreshedMinsAgo} />;
}

function ApiAuditDetail({ id, refreshedMinsAgo }: { id: string; refreshedMinsAgo: number }) {
  const load = useApi(`audit/${id}`, (signal) => fetchAuditEvent(id, signal));
  if (load.status === "error" && load.error.status === 404) return <NotFound noun="Audit event" id={id} back={auditBack} refreshedMinsAgo={refreshedMinsAgo} />;
  if (load.status !== "ok") {
    return (
      <DetailShell title={`Audit event ${id}`} subtitle="Audit log" pill={load.status === "error" ? "Unavailable" : "Loading"} back={auditBack} refreshedMinsAgo={refreshedMinsAgo}>
        {load.status === "error" ? <ApiErrorNote error={load.error} /> : <p className="card-sub" aria-busy="true">Loading event</p>}
      </DetailShell>
    );
  }
  const { event: e, previous_event_id: prev, check } = load.data;
  const details = detailLines(e.details);
  return (
    <DetailShell title={actionLabel(e.action)} subtitle={`Event ${e.event_id} · ${e.action}`} pill={resultLabel(e.result)}
      pillTone={e.result === "success" ? "teal" : "red"} back={auditBack} refreshedMinsAgo={refreshedMinsAgo}>
      <section className="grid-2">
        <div className="card" role="region" aria-label="Event">
          <h2>Event <StatusPill status={resultLabel(e.result)} /></h2>
          <Facts items={[
            ["Performed by", e.actor_username ?? "Anonymous"], ["Timestamp · UTC", utcParts(e.occurred_at).join(" · ")], ["Target", e.target ?? "None"],
            ["Source IP", e.ip ?? "Not recorded"], ["Session", e.session_id ?? "None"], ["User ID", e.actor_user_id ?? "None"],
          ]} />
          <Facts cols={1} items={[["Client", e.user_agent ?? "Not recorded"]]} />
          {details.length > 0 ? (
            <ul className="checklist" aria-label="Event details">
              {details.map((line) => <li key={line}><span>{line}</span></li>)}
            </ul>
          ) : <p className="card-sub">No further details recorded.</p>}
          {e.result === "denied" && <Note tone="warn">The request was refused before any data was returned.</Note>}
        </div>
        <div className="card" role="region" aria-label="Integrity">
          <h2>Integrity</h2>
          <dl className="perf-list">
            <div><dt>Row hash · SHA-256</dt><dd><code>{e.row_hash}</code></dd></div>
            <div><dt>Previous hash</dt><dd><code>{e.prev_hash}</code></dd></div>
            <div><dt>Hash matches contents</dt><dd>{check.row_hash_valid ? "Yes" : "No"}</dd></div>
            <div><dt>Linked to previous event</dt><dd>{check.linked_to_previous ? "Yes" : "No"}</dd></div>
          </dl>
          {check.ok
            ? <Note tone="good">This event matches its hash and links to the event before it.</Note>
            : <div role="alert"><Note tone="warn">This event fails its integrity check: it was changed after it was written, or the chain around it was.</Note></div>}
          <div className="table-actions spaced">
            {prev && <Link className="btn" to={auditPath(prev)}>Previous event <ArrowRight size={12} /></Link>}
            <Link className="btn" to={paths.audit}>All events</Link>
          </div>
        </div>
      </section>
    </DetailShell>
  );
}

function DemoAuditDetail({ id, refreshedMinsAgo }: { id?: string; refreshedMinsAgo: number }) {
  const e = findById(audit.rows, id);
  if (!e) return <NotFound noun="Audit event" id={id} back={auditBack} refreshedMinsAgo={refreshedMinsAgo} />;
  const d = audit.detail[e.id];
  return (
    <DetailShell title={e.action} subtitle={`${e.id} · ${e.actionSub}`} pill={e.result} pillTone={e.result === "Denied" ? "red" : "teal"} back={auditBack} refreshedMinsAgo={refreshedMinsAgo}>
      <section className="grid-2">
        <div className="card" role="region" aria-label="Event">
          <h2>Event <StatusPill status={e.result} /></h2>
          <p className="narrative">{d?.narrative ?? `${e.actor} · ${e.action} · ${e.record} (${e.recordSub}).`}</p>
          <Facts items={[
            ["Performed by", `${e.actor} · ${e.role}`], ["Timestamp · UTC", e.time], ["Record", <RecordLink key="r" id={e.record} />],
            ["Entity", e.recordSub], ["Source", e.source], ["Source IP", e.ip],
          ]} />
          {e.change && <Facts items={[["Changed field", e.change.field], ["Before", e.change.before], ["After", e.change.after]]} />}
          {e.change && <p className="narrative">Reason: {e.change.reason}</p>}
          {e.result === "Denied" && <Note tone="warn">Request blocked before any data was returned.</Note>}
          <Note tone="good">This event is append-only and cannot be modified or deleted.</Note>
          <Note>Demo record: this event comes from sample data, not the audit log.</Note>
        </div>
        <div className="card" role="region" aria-label="Evidence manifest">
          <h2>Evidence manifest</h2>
          {d ? (
            <dl className="perf-list">
              {([["Request", d.request], ["Session", d.session], ["Authentication", d.authentication], ["Authorization", d.authorization], ["Integrity digest · SHA-256", d.digest]] as [string, string][])
                .map(([k, v]) => <div key={k}><dt>{k}</dt><dd>{v}</dd></div>)}
            </dl>
          ) : <p className="card-sub">The signed manifest for this event is held in immutable storage and included in exports.</p>}
          <div className="table-actions spaced">
            {recordPath(e.record) && <Link className="btn" to={recordPath(e.record)!}>Open {e.record} <ArrowRight size={12} /></Link>}
            <Link className="btn" to={paths.audit}>All events</Link>
          </div>
        </div>
      </section>
    </DetailShell>
  );
}
