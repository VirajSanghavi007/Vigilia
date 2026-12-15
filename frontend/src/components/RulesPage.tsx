import { useState } from "react";
import { ArrowDownUp, ArrowRight, Download, Plus, Search } from "lucide-react";
import { createRule, fetchRules, RULE_STATUSES, SEVERITIES, TYPOLOGIES, updateRule, type DetectionRule, type RuleInput } from "../lib/governanceApi";
import { humanize, utcParts } from "../lib/ledgerApi";
import { uniqueValues } from "../lib/queue";
import { paths, rulePath } from "../routes";
import { RegisterLoad, RegisterSelect, useRegisterSave } from "./GovernanceParts";
import { useExport } from "./Notice";
import { Facts, More, MoreFilters } from "./OpsParts";
import { Assignee, FilterSelect, QueuePager, StatusPill, Tabs } from "./QueueParts";
import { useApi } from "./useLedger";
import { PAGE_SIZE, useTable } from "./useTable";

const TITLE = "Detection rule library";
const SEVERITY_RANK = { critical: 4, high: 3, medium: 2, low: 1 };

export const ruleType = (key: string) => key.startsWith("SC-") ? "Screening" : "Monitoring";

export function RulesPage() {
  const load = useApi("rules", fetchRules);
  const [changes, setChanges] = useState<Record<string, DetectionRule>>({});
  const [creating, setCreating] = useState(false);
  const form = useRegisterSave();
  const exportCsv = useExport();
  const rows = (load.status === "ok" ? load.data : []).map((row) => changes[row.key] ?? row);
  for (const row of Object.values(changes)) {
    if (!rows.some((entry) => entry.key === row.key)) rows.push(row);
  }
  const tbl = useTable(rows.map((row) => ({ ...row, id: row.key })), {
    tabs: { rules: () => true, models: () => false, changes: (x) => x.status === "testing", validation: () => false },
    filters: { Status: (x) => humanize(x.status), Type: (x) => ruleType(x.key), Owner: (x) => x.created_by, Severity: (x) => humanize(x.severity) },
    search: (x) => [x.key, x.name, x.typology, x.description],
    rank: (x) => SEVERITY_RANK[x.severity],
  }, "rules");
  const selected = tbl.focus;
  const count = (status: DetectionRule["status"]) => rows.filter((x) => x.status === status).length;

  return <>
    <section className="card overview-card" aria-label="Overview">
      <div className="card-head"><h2>Overview</h2></div>
      {load.status === "ok" && <Facts items={[
        ...RULE_STATUSES.map((status): [string, number] => [humanize(status), count(status)]),
        ["Open alerts", rows.reduce((total, row) => total + row.open_alert_count, 0)],
      ]} />}
    </section>
    <div className="card" role="region" aria-label="Model monitoring">
      <div className="card-head"><h2>Model monitoring</h2><More to={paths.ruleModel}>Model details</More></div>
    </div>
    <section className="card table-card" aria-label={TITLE}>
      <div className="card-head">
        <div><h2>{TITLE}</h2><p className="card-sub">Alert counts include all detection dates. Rule status tracks the configuration workflow.</p></div>
        <div className="table-actions">
          <button className="btn" disabled={load.status !== "ok"} onClick={() => exportCsv("rules", tbl.visible)}><Download size={13} />Export</button>
          <button className="btn primary" disabled={form.busy} onClick={() => { form.clearError(); setCreating(!creating); }}><Plus size={13} />Create rule</button>
        </div>
      </div>
      <RegisterLoad load={load} noun="rules" />
      {creating && <form className="toolbar" onSubmit={(event) => form.save(event, (data) => createRule({
        key: String(data.get("key")), name: String(data.get("name")), description: String(data.get("description")),
        typology: data.get("typology") as RuleInput["typology"], severity: data.get("severity") as RuleInput["severity"],
      }), (row) => {
        setChanges((previous) => ({ ...previous, [row.key]: row }));
        tbl.setTab("rules");
        tbl.select(row.key);
        setCreating(false);
        return "Rule " + row.key + " created in testing";
      })}>
        <label>Rule key<input name="key" required pattern="[a-zA-Z0-9][a-zA-Z0-9_\-]{0,62}" /></label>
        <label>Rule name<input name="name" required maxLength={200} /></label>
        <RegisterSelect label="Typology" name="typology" values={TYPOLOGIES} />
        <RegisterSelect label="Severity" name="severity" values={SEVERITIES} initial="medium" />
        <label>Description<textarea name="description" maxLength={4000} /></label>
        <button className="btn primary" disabled={form.busy}>Save new rule</button>
        {form.error && <p role="alert">{form.error}</p>}
      </form>}
      <Tabs active={tbl.tab} onChange={tbl.setTab} tabs={[
        { id: "rules", label: "Detection rules", count: rows.length },
        { id: "models", label: "Models" },
        { id: "changes", label: "Change requests", count: count("testing") },
        { id: "validation", label: "Validation history" },
      ]} />
      <div className="toolbar">
        <label className="search grow"><Search size={14} /><input placeholder="Search rule ID, name or typology" aria-label="Search rules" value={tbl.query} onChange={(e) => tbl.setQuery(e.target.value)} /></label>
        <FilterSelect label="Status" value={tbl.filters.Status} options={RULE_STATUSES.map(humanize)} onChange={(v) => tbl.setFilter("Status", v)} />
        <FilterSelect label="Type" value={tbl.filters.Type} options={["Monitoring", "Screening"]} onChange={(v) => tbl.setFilter("Type", v)} />
        <FilterSelect label="Owner" value={tbl.filters.Owner} options={uniqueValues(rows, (x) => x.created_by)} onChange={(v) => tbl.setFilter("Owner", v)} />
        <MoreFilters options={{ Severity: SEVERITIES.map(humanize) }} values={tbl.filters} onChange={tbl.setFilter} />
        <button className="btn sort" onClick={tbl.flipSort}><ArrowDownUp size={13} />Priority: {tbl.dir === "desc" ? "Highest first" : "Lowest first"}</button>
      </div>
      <div className="table-scroll"><table>
        <thead><tr><th>Rule ID / name</th><th>Detection logic</th><th>Status</th><th className="right">Alerts</th><th>Severity</th><th>Created by</th><th>Last updated · UTC</th><th className="right">Action</th></tr></thead>
        <tbody>
          {tbl.p.items.map((row) => <tr key={row.key} className={selected?.key === row.key ? "featured" : undefined}>
            <td><div className="id-cell">{row.key}</div><div className="entity-meta">{row.name}</div></td>
            <td>{row.description}<div className="entity-meta">{row.typology}</div></td>
            <td><StatusPill status={humanize(row.status)} /></td>
            <td className="right num">{row.alert_count}<div className="entity-meta">{row.open_alert_count} open</div></td>
            <td>{humanize(row.severity)}</td><td><Assignee name={row.created_by} /></td><td>{utcParts(row.updated_at).join(" · ")}</td>
            <td className="right"><button className="link" onClick={() => tbl.select(row.key)}>{row.status === "testing" ? "Review test" : "Configure"} <ArrowRight size={12} /></button></td>
          </tr>)}
          {load.status === "ok" && tbl.p.items.length === 0 && <tr><td colSpan={8} className="empty">
            {tbl.tab === "models" ? <More to={paths.ruleModel}>View model monitoring</More> :
              tbl.tab === "validation" ? <More to={paths.audit}>View audit history</More> : "No rules match these filters"}
          </td></tr>}
        </tbody>
      </table></div>
      {load.status === "ok" && <QueuePager p={tbl.p} total={tbl.visible.length} noun="rules" pageSize={PAGE_SIZE} onPage={tbl.setPage} />}
    </section>
    <section className="grid-2">
      {selected && <div className="card" role="region" aria-label="Selected rule">
        <div className="card-head"><div><h2>Selected rule · {selected.key}</h2><p className="card-sub">{selected.name}</p></div>
          <More to={rulePath(selected.key)}>View logic</More>
        </div>
        <RuleEditor key={selected.key} rule={selected} onSave={(row) => setChanges((previous) => ({ ...previous, [row.key]: row }))} />
      </div>}
      <div className="card" role="region" aria-label="Change control">
        <div className="card-head"><h2>Change control</h2><More to={paths.audit}>Review changes</More></div>
      </div>
    </section>
  </>;
}

export function RuleEditor({ rule, onSave }: { rule: DetectionRule; onSave: (row: DetectionRule) => void }) {
  const form = useRegisterSave();
  return <form className="toolbar" onSubmit={(event) => form.save(event, (data) => updateRule(rule.key, {
    status: data.get("status") as DetectionRule["status"], description: String(data.get("description")),
  }), (row) => { onSave(row); return "Rule " + row.key + " saved"; })}>
    <RegisterSelect name="status" label="Rule status" values={RULE_STATUSES} initial={rule.status} />
    <label>Description<textarea name="description" defaultValue={rule.description} maxLength={4000} /></label>
    <button className="btn primary" disabled={form.busy}>Save rule</button>
    {form.error && <p role="alert">{form.error}</p>}
  </form>;
}
