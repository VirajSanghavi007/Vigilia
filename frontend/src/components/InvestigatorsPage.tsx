import { useEffect, useState } from "react";
import { AlarmClock, ArrowRight, Briefcase, Download, Gauge, Inbox, Users } from "lucide-react";
import { Link } from "react-router-dom";
import { investigators as demoData, type Assignment } from "../data/ops";
import {
  canUseDemoAlerts, fetchAlerts, patchAlert, type AlertOut,
} from "../lib/alertsApi";
import { roleLabel } from "../lib/authApi";
import { initials } from "../lib/format";
import {
  autoAssignAlerts, fetchInvestigators, suggestedInvestigator, toInvestigatorAssignment,
  type InvestigatorOut, type InvestigatorsOut, type LiveAssignment,
} from "../lib/investigatorsApi";
import { capacityTone } from "../lib/ops";
import { alertPath, casePath, paths } from "../routes";
import { SEVERITY_RANK, uniqueValues } from "../lib/queue";
import { useLedgerNow } from "./LedgerMeta";
import { ActivityCard, More, Note } from "./OpsParts";
import { AlertLoadNotice, Assignee, FilterSelect, SeverityPill, StatCards, Tabs } from "./QueueParts";
import { PAGE_SIZE, useTable } from "./useTable";
import { useApi } from "./useLedger";
import { useExport, useNotice } from "./Notice";

const D = "Assignment & escalation desk";
const plural = (n: number, word: string, pluralWord = `${word}s`) => `${n} ${n === 1 ? word : pluralWord}`;

export function teamOf(name: string | null): string {
  const surname = name?.split(" ").at(-1);
  const p = surname ? demoData.team.find((t) => t.name.split(" ").at(-1) === surname) : undefined;
  return p?.role.split(" · ")[1] ?? "Unassigned";
}

interface InvestigatorsBundle {
  investigators: InvestigatorsOut;
  alerts: AlertOut[];
}

async function fetchInvestigatorsBundle(signal: AbortSignal): Promise<InvestigatorsBundle> {
  const [investigators, page] = await Promise.all([
    fetchInvestigators(signal),
    fetchAlerts({ status: ["new", "in_review", "escalated"], limit: 50, offset: 0 }, signal),
  ]);
  return { investigators, alerts: page.items };
}

export function InvestigatorsPage() {
  const [nonce, setNonce] = useState(0);
  const load = useApi(`investigators|${nonce}`, fetchInvestigatorsBundle);
  const [cached, setCached] = useState<InvestigatorsBundle | null>(null);
  useEffect(() => {
    if (load.status === "ok") setCached(load.data);
  }, [load]);

  const live = load.status === "ok" ? load.data : cached;
  const demo = live === null && (load.status === "loading" || (load.status === "error" && canUseDemoAlerts(load.error)));
  const now = useLedgerNow();
  const refresh = () => setNonce((n) => n + 1);

  return (
    <>
      <AlertLoadNotice load={live !== null && load.status !== "error" ? undefined : load} noun="investigators" demo={demo} />
      {demo && <DemoInvestigatorsView />}
      {!demo && live !== null && <LiveInvestigatorsView data={live} now={now} onRefresh={refresh} />}
    </>
  );
}

function LiveInvestigatorsView({
  data, now, onRefresh,
}: {
  data: InvestigatorsBundle;
  now: number;
  onRefresh: () => void;
}) {
  const notify = useNotice();
  const exportCsv = useExport();
  const [busy, setBusy] = useState(false);
  const [actionError, setActionError] = useState("");

  const team = data.investigators.items;
  const unassignedOpen = data.investigators.unassigned_open_alerts;
  const suggested = suggestedInvestigator(team);
  const rows = data.alerts.map((a) => toInvestigatorAssignment(a, suggested, now));

  const tbl = useTable<LiveAssignment>(rows, {
    tabs: {
      all: () => true,
      attention: (x) => !x.owner || x.late,
      completed: () => false,
    },
    filters: {
      Owner: (x) => x.owner ?? "Unassigned",
      Priority: (x) => x.priority,
    },
    search: (x) => [x.id, x.entity],
    rank: (x) => SEVERITY_RANK[x.priority] * 10 + (x.late ? 5 : 0) + (x.owner ? 0 : 1),
  }, "all");

  const assignedOpen = team.reduce((sum, p) => sum + p.open_alerts, 0);
  const totalBreached = team.reduce((sum, p) => sum + p.breached_slas, 0);
  const totalClosed = team.reduce((sum, p) => sum + p.closed_alerts, 0);
  const totalOpen = assignedOpen + unassignedOpen;
  const criticalUnassigned = rows.filter((x) => !x.owner && x.priority === "Critical").length;
  const maxOpen = Math.max(1, ...team.map((p) => p.open_alerts));

  const stageCounts = [
    { label: "New", count: data.alerts.filter((a) => a.status === "new").length, color: "var(--accent)" },
    { label: "In review", count: data.alerts.filter((a) => a.status === "in_review").length, color: "var(--high)" },
    { label: "Escalated", count: data.alerts.filter((a) => a.status === "escalated").length, color: "var(--critical)" },
  ];

  async function assignOne(row: LiveAssignment) {
    if (busy || !row.suggestedUsername || !row.suggested) return;
    setBusy(true);
    setActionError("");
    try {
      await patchAlert(row.id, { assignee: row.suggestedUsername });
      notify(`${row.id} assigned to ${row.suggested}`);
      onRefresh();
    } catch (error) {
      setActionError(error instanceof Error ? error.message : "Assignment failed.");
    } finally {
      setBusy(false);
    }
  }

  async function autoAssign() {
    if (busy) return;
    setBusy(true);
    setActionError("");
    try {
      const result = await autoAssignAlerts();
      if (result.assigned_count === 0) {
        notify("Nothing to assign: all open alerts already have an owner");
      } else if (result.assigned_count === 1) {
        notify(`${result.assigned[0].id} assigned to ${result.assigned[0].assignee}`);
      } else {
        notify(`Assigned ${result.assigned_count} alerts`);
      }
      onRefresh();
    } catch (error) {
      setActionError(error instanceof Error ? error.message : "Auto-assignment failed.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <StatCards label="Team metrics" cards={[
        { label: "Active investigators", value: team.length, note: `${team.length} active`, noteTone: team.length > 0 ? "good" : "warn", sub: "Alert-handling permissions", icon: <Users size={13} />, tone: "teal" },
        { label: "Assigned open alerts", value: assignedOpen, note: `${totalOpen} total open`, noteTone: "accent", sub: `${unassignedOpen} awaiting assignment`, icon: <Briefcase size={13} />, tone: "blue" },
        { label: "Unassigned alerts", value: unassignedOpen, note: `${criticalUnassigned} critical in view`, noteTone: unassignedOpen > 0 ? "bad" : "good", sub: "Open alerts without owner", icon: <Inbox size={13} />, tone: "amber" },
        { label: "Alerts closed", value: totalClosed, note: "Resolved by team", noteTone: "good", sub: "Completed investigations", icon: <Gauge size={13} />, tone: "teal" },
        { label: "Breached SLAs", value: totalBreached, note: totalBreached > 0 ? "Action required" : "None overdue", noteTone: totalBreached > 0 ? "bad" : "good", sub: "Open alerts past SLA", icon: <AlarmClock size={13} />, tone: "red" },
      ]} />

      <section className="people" aria-label="Investigators">
        {team.map((p: InvestigatorOut) => (
          <div className="card person" key={p.username} role="region" aria-label={p.display_name}>
            <div className="person-head">
              <span className="avatar">{initials(p.display_name)}</span>
              <div style={{ flex: 1 }}>
                <div className="entity-name">{p.display_name}</div>
                <div className="entity-meta">{p.username} · {roleLabel(p.roles)}</div>
              </div>
              <span className="live-tag"><span className="dot green" />Active</span>
            </div>
            <div className="person-nums">
              <div><span className="card-sub">Open alerts</span><span className="big">{plural(p.open_alerts, "alert")}</span></div>
              <div><span className="card-sub">Closed</span><span className="big">{plural(p.closed_alerts, "alert")}</span></div>
              <div><span className={`big delta ${p.breached_slas > 0 ? "bad" : "good"}`}>{plural(p.breached_slas, "breach", "breaches")}</span></div>
            </div>
            <div className="track thin"><span style={{ width: `${(p.open_alerts / maxOpen) * 100}%`, background: `var(--${p.breached_slas > 0 ? "critical" : "accent"})` }} /></div>
            <div className="card-foot">
              <span>{p.open_alerts === 0 ? "Available for assignment" : `${p.open_alerts} open · ${p.breached_slas} SLA breached`}</span>
              <More to={paths.alerts}>View alerts</More>
            </div>
          </div>
        ))}
        {team.length === 0 && (
          <div className="card person" role="region" aria-label="No investigators">
            <p className="card-sub">No active investigators with alert-handling permissions.</p>
          </div>
        )}
      </section>

      <section className="card table-card" aria-label={D}>
        <div className="card-head">
          <div>
            <h2>{D} <span className="pill teal">{unassignedOpen} alerts unassigned</span></h2>
            <p className="card-sub">Suggested owners reflect fewest open alerts · All times UTC</p>
          </div>
          <div className="table-actions">
            <button className="btn" onClick={() => exportCsv("assignments", tbl.visible)}><Download size={13} />Export</button>
            <button className="btn primary" disabled={busy || team.length === 0} onClick={() => void autoAssign()}>Auto-assign work</button>
          </div>
        </div>
        {actionError && <p className="bad" role="alert">{actionError}</p>}
        <Tabs active={tbl.tab} onChange={tbl.setTab} tabs={[
          { id: "all", label: "All open", count: rows.length },
          { id: "attention", label: "Needs attention", count: rows.filter((x) => !x.owner || x.late).length },
          { id: "completed", label: "Completed", count: totalClosed },
        ]} />
        <div className="toolbar">
          <FilterSelect label="Owner" value={tbl.filters.Owner} options={uniqueValues(rows, (x) => x.owner ?? "Unassigned")} onChange={(v) => tbl.setFilter("Owner", v)} />
          <FilterSelect label="Priority" value={tbl.filters.Priority} options={["Critical", "High", "Medium", "Low"]} onChange={(v) => tbl.setFilter("Priority", v)} />
        </div>
        <div className="table-scroll">
          <table>
            <thead><tr><th>Record</th><th>Customer / typology</th><th>Priority</th><th>Current owner</th><th>Deadline · UTC</th><th>Suggested owner</th><th className="right">Action</th></tr></thead>
            <tbody>
              {tbl.p.items.map((x) => (
                <tr key={x.id}>
                  <td><div className="id-cell">{x.id}</div><div className="entity-meta">{x.kind}</div></td>
                  <td><div className="entity-name">{x.entity}</div><div className="entity-meta">{x.typology}</div></td>
                  <td><SeverityPill level={x.priority} /></td>
                  <td><Assignee name={x.owner} /><div className="entity-meta">{x.ownerNote}</div></td>
                  <td><div>{x.deadline}</div><div className={`entity-meta${x.late ? " bad" : ""}`}>{x.deadlineNote}</div></td>
                  <td><Assignee name={x.suggested} /><div className="entity-meta">{x.suggestedNote}</div></td>
                  <td className="right">{x.action === "Review"
                    ? <Link className="btn small" to={alertPath(x.id)} aria-label={`Review ${x.id}`}>Review <ArrowRight size={12} /></Link>
                    : <button className="btn small primary" disabled={busy || !x.suggestedUsername} onClick={() => void assignOne(x)}>Assign <ArrowRight size={12} /></button>}</td>
                </tr>
              ))}
              {tbl.p.items.length === 0 && (
                <tr><td colSpan={7} className="empty">{tbl.tab === "completed" ? "Completed assignments are archived in the audit log" : "No assignments match these filters"}</td></tr>
              )}
            </tbody>
          </table>
        </div>
        <div className="table-foot">
          <span>Showing {tbl.p.items.length} of {tbl.visible.length} open alerts · {assignedOpen} assigned across {team.length} investigators</span>
          <span>Rows per page: {PAGE_SIZE}</span>
        </div>
      </section>

      <section className="grid-3 even">
        <div className="card" role="region" aria-label="Workload by investigation stage">
          <div className="card-head"><div><h2>Workload by investigation stage</h2><p className="card-sub">{data.alerts.length} open alerts · Top queue view</p></div><More to={paths.alerts}>Alert queue</More></div>
          <ul className="dist-list">
            {stageCounts.map((s) => <li key={s.label}><span className="dot" style={{ background: s.color }} />{s.label}<strong>{plural(s.count, "alert")}</strong></li>)}
          </ul>
          <p className="foot-note">{totalBreached} SLA breaches · {unassignedOpen} unassigned</p>
        </div>
        <div className="card" role="region" aria-label="Coverage & assignment guidance">
          <h2>Coverage & assignment guidance</h2>
          <p className="card-sub">Least-loaded routing · All times UTC</p>
          <Note>
            {suggested
              ? `${suggested.display_name} (${suggested.username}) has the fewest open alerts (${suggested.open_alerts}).`
              : "No active investigators are available for assignment."}
          </Note>
          <div className="table-actions spaced">
            <Link className="btn" to={paths.alerts}>Alert queue</Link>
            <Link className="btn" to={paths.assignmentPolicy}>Assignment policy</Link>
          </div>
        </div>
        <div className="card" role="region" aria-label="Recent team activity">
          <div className="card-head"><div><h2>Recent team activity</h2><p className="card-sub">All times UTC</p></div><More to={paths.audit}>View audit log</More></div>
          <p className="card-sub">Alert assignments and workflow updates are recorded in the audit log.</p>
        </div>
      </section>
    </>
  );
}

function DemoInvestigatorsView() {
  const notify = useNotice();
  const exportCsv = useExport();
  const tbl = useTable<Assignment>(demoData.rows, {
    tabs: { attention: () => true, all: () => true, completed: () => false },
    filters: { Team: (x) => teamOf(x.suggested), Priority: (x) => x.priority },
    search: (x) => [x.id, x.entity],
    rank: (x) => SEVERITY_RANK[x.priority] * 10 + (x.late ? 5 : 0) + (x.owner ? 0 : 1),
  }, "attention");
  const stageTotal = demoData.stages.reduce((s, x) => s + x.count, 0);

  return (
    <>
      <StatCards label="Team metrics" cards={[
        { label: "Active investigators", value: 4, note: "4 online", noteTone: "good", sub: "Financial crime operations", icon: <Users size={13} />, tone: "teal" },
        { label: "Assigned cases", value: 12, note: "14 open cases", noteTone: "accent", sub: "2 awaiting assignment", icon: <Briefcase size={13} />, tone: "blue" },
        { label: "Unassigned alerts", value: 12, note: "3 critical priority", noteTone: "bad", sub: "27 open alerts in queue", icon: <Inbox size={13} />, tone: "amber" },
        { label: "Team utilization", value: "76%", note: "Within target", noteTone: "good", sub: "Target range: 65–85%", icon: <Gauge size={13} />, tone: "teal" },
        { label: "Overdue cases", value: 2, note: "Oldest: 18h", noteTone: "bad", sub: "Review with team lead", icon: <AlarmClock size={13} />, tone: "red" },
      ]} />

      <section className="people" aria-label="Investigators">
        {demoData.team.map((p) => (
          <div className="card person" key={p.name} role="region" aria-label={p.name}>
            <div className="person-head">
              <span className="avatar">{initials(p.name)}</span>
              <div style={{ flex: 1 }}><div className="entity-name">{p.name}</div><div className="entity-meta">{p.role}</div></div>
              <span className="live-tag"><span className="dot green" />Online</span>
            </div>
            <div className="person-nums">
              <div><span className="card-sub">Open cases</span><span className="big">{plural(p.openCases, "case")}</span></div>
              <div><span className="card-sub">Assigned alerts</span><span className="big">{plural(p.alerts, "alert")}</span></div>
              <div><span className={`big delta ${capacityTone(p.capacity)}`}>{p.capacity}% capacity</span></div>
            </div>
            <div className="track thin"><span style={{ width: `${p.capacity}%`, background: `var(--${capacityTone(p.capacity) === "good" ? "accent" : capacityTone(p.capacity) === "warn" ? "medium" : "critical"})` }} /></div>
            <div className="card-foot"><span>{p.note}</span><More to={paths.cases}>View workload</More></div>
          </div>
        ))}
      </section>

      <section className="card table-card" aria-label={D}>
        <div className="card-head">
          <div>
            <h2>{D} <span className="pill teal">2 cases · 12 alerts unassigned</span></h2>
            <p className="card-sub">Suggested owners reflect skill coverage and current capacity · All times UTC</p>
          </div>
          <div className="table-actions"><button className="btn" onClick={() => exportCsv("assignments", tbl.visible)}><Download size={13} />Export</button><button className="btn primary" disabled>Auto-assign work</button></div>
        </div>
        <Tabs active={tbl.tab} onChange={tbl.setTab} tabs={[
          { id: "attention", label: "Needs attention", count: demoData.tabCounts.attention },
          { id: "all", label: "All assignments", count: demoData.tabCounts.all },
          { id: "completed", label: "Completed today", count: demoData.tabCounts.completed },
        ]} />
        <div className="toolbar">
          <FilterSelect label="Team" value={tbl.filters.Team} options={uniqueValues(demoData.rows, (x) => teamOf(x.suggested))} onChange={(v) => tbl.setFilter("Team", v)} />
          <FilterSelect label="Priority" value={tbl.filters.Priority} options={["Critical", "High", "Medium", "Low"]} onChange={(v) => tbl.setFilter("Priority", v)} />
        </div>
        <div className="table-scroll">
          <table>
            <thead><tr><th>Record</th><th>Customer / typology</th><th>Priority</th><th>Current owner</th><th>Deadline · UTC</th><th>Suggested owner</th><th className="right">Action</th></tr></thead>
            <tbody>
              {tbl.p.items.map((x) => (
                <tr key={x.id}>
                  <td><div className="id-cell">{x.id}</div><div className="entity-meta">{x.kind}</div></td>
                  <td><div className="entity-name">{x.entity}</div><div className="entity-meta">{x.typology}</div></td>
                  <td><SeverityPill level={x.priority} /></td>
                  <td><Assignee name={x.owner} /><div className="entity-meta">{x.ownerNote}</div></td>
                  <td><div>{x.deadline}</div><div className={`entity-meta${x.late ? " bad" : ""}`}>{x.deadlineNote}</div></td>
                  <td><Assignee name={x.suggested} /><div className="entity-meta">{x.suggestedNote}</div></td>
                  <td className="right">{x.action === "Review"
                    ? <Link className="btn small" to={x.id.startsWith("ALT-") ? alertPath(x.id) : casePath(x.id)} aria-label={`Review ${x.id}`}>Review <ArrowRight size={12} /></Link>
                    : <button className="btn small primary" disabled>{x.action} <ArrowRight size={12} /></button>}</td>
                </tr>
              ))}
              {tbl.p.items.length === 0 && (
                <tr><td colSpan={7} className="empty">{tbl.tab === "completed" ? "Completed assignments are archived in the audit log" : "No assignments match these filters"}</td></tr>
              )}
            </tbody>
          </table>
        </div>
        <div className="table-foot"><span>Showing {tbl.p.items.length} attention items · 12 assigned cases across 4 investigators</span><span>Rows per page: {PAGE_SIZE}</span></div>
      </section>

      <section className="grid-3 even">
        <div className="card" role="region" aria-label="Workload by investigation stage">
          <div className="card-head"><div><h2>Workload by investigation stage</h2><p className="card-sub">{stageTotal} assigned cases · Current team portfolio</p></div><More to={paths.cases}>Case queue</More></div>
          <ul className="dist-list">
            {demoData.stages.map((s) => <li key={s.label}><span className="dot" style={{ background: s.color }} />{s.label}<strong>{plural(s.count, "case")}</strong></li>)}
          </ul>
          <p className="foot-note">4 reviews due today · 1 awaiting approval</p>
        </div>
        <div className="card" role="region" aria-label="Coverage & assignment guidance">
          <h2>Coverage & assignment guidance</h2>
          <p className="card-sub">Monday, Sep 28 · 08:00–18:00 UTC</p>
          <ul className="checklist">
            <li><span><strong>L2 / cross-border</strong><span className="card-sub">D. Cho · M. Alvarez</span></span></li>
            <li><span><strong>Retail / KYC</strong><span className="card-sub">N. Karim · A. Patel</span></span></li>
          </ul>
          <Note>Nadia Karim has the most available capacity. Route critical cases through an L2 reviewer before final disposition.</Note>
          <div className="table-actions spaced"><button className="btn" onClick={() => notify("Availability editing is not part of this demo: the team on this page is sample data")}>Manage availability</button><Link className="btn" to={paths.assignmentPolicy}>Assignment policy</Link></div>
        </div>
        <ActivityCard title="Recent team activity" sub="Today · All times UTC" link="View audit log" to={paths.audit} items={demoData.activity} />
      </section>
    </>
  );
}
