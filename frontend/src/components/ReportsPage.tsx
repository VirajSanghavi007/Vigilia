import { useState } from "react";
import { CalendarClock, Download, Plus, Search } from "lucide-react";
import { Link } from "react-router-dom";
import { createReport, fetchReports, REPORT_STATUSES, updateReport, type SarReport } from "../lib/governanceApi";
import { humanize, utcParts } from "../lib/ledgerApi";
import { uniqueValues } from "../lib/queue";
import { alertPath, paths, reportPath } from "../routes";
import { RegisterLoad, RegisterSelect, useRegisterSave } from "./GovernanceParts";
import { useExport, useNotice } from "./Notice";
import { Facts, More, MoreFilters } from "./OpsParts";
import { Assignee, FilterSelect, QueuePager, StatusPill, Tabs } from "./QueueParts";
import { useApi } from "./useLedger";
import { PAGE_SIZE, useTable } from "./useTable";

const TITLE = "Regulatory report register";
const STAGES = { draft: 3, in_review: 2, filed: 1 };

export function ReportsPage() {
  const load = useApi("reports", fetchReports);
  const [changes, setChanges] = useState<Record<string, SarReport>>({});
  const [creating, setCreating] = useState(false);
  const form = useRegisterSave();
  const notify = useNotice();
  const exportCsv = useExport();
  const rows = [...Object.values(changes).reverse(), ...(load.status === "ok" ? load.data.filter((r) => !changes[r.id]) : [])];
  const tbl = useTable(rows, {
    tabs: { all: () => true, draft: (x) => x.status === "draft", review: (x) => x.status === "in_review", filed: (x) => x.status === "filed" },
    filters: { Type: () => "SAR", Status: (x) => humanize(x.status), Owner: (x) => x.created_by, Customer: (x) => String(x.customer_id) },
    search: (x) => [x.id, x.title, String(x.customer_id), ...x.alert_ids],
    rank: (x) => STAGES[x.status],
  }, "all");
  const selected = tbl.focus;
  const count = (status: SarReport["status"]) => rows.filter((x) => x.status === status).length;

  return <>
    <section className="card overview-card" aria-label="Reporting overview">
      <div className="card-head"><h2>Reporting overview</h2></div>
      {load.status === "ok" && <Facts items={REPORT_STATUSES.map((status) => [humanize(status), count(status)])} />}
    </section>
    <section className="card table-card" aria-label={TITLE}>
      <div className="card-head">
        <div><h2>{TITLE}</h2><p className="card-sub">Suspicious activity reports · All times UTC</p></div>
        <div className="table-actions">
          <button className="btn" disabled={load.status !== "ok"} onClick={() => exportCsv("reports", tbl.visible.map(({ id, title, status, alert_ids, customer_id, created_by, created_at, filed_at }) => ({ id, title, status, alert_ids, customer_id, created_by, created_at, filed_at })))}><Download size={13} />Export</button>
          <button className="btn primary" disabled={form.busy} onClick={() => { form.clearError(); setCreating(!creating); }}><Plus size={13} />Create report</button>
        </div>
      </div>
      <RegisterLoad load={load} noun="reports" />
      {creating && <form className="toolbar" onSubmit={(event) => form.save(event, (data) => createReport({
        title: String(data.get("title")), alert_ids: String(data.get("alerts")).split(/[\s,]+/).filter(Boolean),
      }), (row) => {
        setChanges((previous) => ({ ...previous, [row.id]: row }));
        tbl.setTab("all");
        tbl.select(row.id);
        setCreating(false);
        return "Draft " + row.id + " created";
      })}>
        <label>Report title<input name="title" required maxLength={200} /></label>
        <label>Alert IDs<input name="alerts" required placeholder="ALT-000001, ALT-000002" /></label>
        <button className="btn primary" disabled={form.busy}>Save draft</button>
        {form.error && <p role="alert">{form.error}</p>}
      </form>}
      <Tabs active={tbl.tab} onChange={tbl.setTab} tabs={[
        { id: "all", label: "All reports", count: rows.length },
        { id: "draft", label: "Draft", count: count("draft") },
        { id: "review", label: "In review", count: count("in_review") },
        { id: "filed", label: "Filed", count: count("filed") },
      ]} />
      <div className="toolbar">
        <label className="search grow"><Search size={14} /><input placeholder="Search report ID, alert or customer" aria-label="Search reports" value={tbl.query} onChange={(e) => tbl.setQuery(e.target.value)} /></label>
        <FilterSelect label="Type" value={tbl.filters.Type} options={["SAR"]} onChange={(value) => tbl.setFilter("Type", value)} />
        <FilterSelect label="Status" value={tbl.filters.Status} options={REPORT_STATUSES.map(humanize)} onChange={(value) => tbl.setFilter("Status", value)} />
        <FilterSelect label="Owner" value={tbl.filters.Owner} options={uniqueValues(rows, (x) => x.created_by)} onChange={(value) => tbl.setFilter("Owner", value)} />
        <MoreFilters options={{ Customer: uniqueValues(rows, (x) => String(x.customer_id)) }} values={tbl.filters} onChange={tbl.setFilter} />
      </div>
      <div className="table-scroll"><table>
        <thead><tr><th>Report / title</th><th>Customer / evidence</th><th>Status</th><th>Prepared by</th><th>Created · UTC</th><th>Filed · UTC</th></tr></thead>
        <tbody>
          {tbl.p.items.map((row) => <tr key={row.id} className={selected?.id === row.id ? "featured" : undefined}>
            <td><button className="id-cell id-link" aria-label={"Open " + row.id} onClick={() => tbl.select(row.id)}>{row.id}</button><div className="entity-meta">{row.title}</div></td>
            <td>{row.customer_id}<div className="entity-meta">{row.alert_ids.length} linked alerts</div></td>
            <td><StatusPill status={humanize(row.status)} /></td><td><Assignee name={row.created_by} /></td>
            <td>{utcParts(row.created_at).join(" · ")}</td><td>{row.filed_at ? utcParts(row.filed_at).join(" · ") : "Pending"}</td>
          </tr>)}
          {load.status === "ok" && tbl.p.items.length === 0 && <tr><td colSpan={6} className="empty">No reports match these filters</td></tr>}
        </tbody>
      </table></div>
      {load.status === "ok" && <QueuePager p={tbl.p} total={tbl.visible.length} noun="reports" pageSize={PAGE_SIZE} onPage={tbl.setPage} />}
    </section>
    <section className="grid-2">
      {selected && <div className="card" role="region" aria-label="Selected report">
        <div className="card-head"><div><h2>Selected report · {selected.id}</h2><p className="card-sub">{selected.title}</p></div>
          <More to={reportPath(selected.id)}>{selected.status === "draft" ? "Open draft" : "Open filing"}</More>
        </div>
        <ReportEditor key={selected.id} report={selected} onSave={(row) => setChanges((previous) => ({ ...previous, [row.id]: row }))} />
      </div>}
      <div className="card" role="region" aria-label="Scheduled reporting">
        <div className="card-head"><h2>Scheduled reporting</h2><More to={paths.reportSchedules}>Manage</More></div>
        <button className="btn" onClick={() => notify("Automated report scheduling is unavailable. Open Manage to view scheduling options.")}><CalendarClock size={13} />Schedule report</button>
      </div>
      <div className="card" role="region" aria-label="Filing performance"><div className="card-head"><h2>Filing performance</h2><More to={paths.analytics}>View analytics</More></div>
        {load.status === "ok" && <Facts items={[["Filed reports", count("filed")]]} />}
      </div>
      <div className="card" role="region" aria-label="Recent reporting activity"><div className="card-head"><h2>Recent reporting activity</h2><More to={paths.audit}>View history</More></div></div>
    </section>
  </>;
}

export function ReportEditor({ report, onSave }: { report: SarReport; onSave: (row: SarReport) => void }) {
  const form = useRegisterSave();
  return <>
    <p className="card-sub">Source alerts {report.alert_ids.map((id) => <span key={id}> <Link to={alertPath(id)}>{id}</Link></span>)}</p>
    <form className="toolbar" onSubmit={(event) => form.save(event, (data) => updateReport(report.id, {
      title: String(data.get("title")), status: data.get("status") as SarReport["status"], narrative: String(data.get("narrative")),
    }), (row) => { onSave(row); return "Report " + row.id + " saved"; })}>
      <label>Report title<input name="title" defaultValue={report.title} required maxLength={200} /></label>
      <RegisterSelect name="status" label="Report status" values={REPORT_STATUSES} initial={report.status} />
      <label>Narrative<textarea name="narrative" defaultValue={report.narrative} maxLength={100000} /></label>
      <button className="btn primary" disabled={form.busy}>Save report</button>
      {form.error && <p role="alert">{form.error}</p>}
    </form>
  </>;
}
