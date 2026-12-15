// Building blocks shared by the Alert queue and Cases pages.
import { useRef, useState, type ReactNode } from "react";
import { ChevronDown, ChevronLeft, ChevronRight } from "lucide-react";
import type { Page } from "../lib/alerts";
import { patchAlert, type AlertOut, type AlertPatch } from "../lib/alertsApi";
import type { Load } from "./useLedger";

export interface StatCard { label: string; value: string | number; note: string; noteTone: "good" | "bad" | "warn" | "accent"; sub: string; icon: ReactNode; tone: "teal" | "amber" | "red" | "blue" }

export function StatCards({ cards, label }: { cards: StatCard[]; label: string }) {
  return (
    <section className="kpis" aria-label={label}>
      {cards.map((k) => (
        <div className="card kpi" key={k.label}>
          <div className="kpi-head">
            <span className="kpi-label">{k.label}</span>
            <span className={`kpi-icon ${k.tone}`}>{k.icon}</span>
          </div>
          <div className="kpi-body">
            <span className="kpi-value">{k.value}</span>
            <span className="kpi-meta">
              <span className={`delta ${k.noteTone}`}>{k.note}</span>
              <span className="kpi-sub">{k.sub}</span>
            </span>
          </div>
        </div>
      ))}
    </section>
  );
}

export interface Tab { id: string; label: string; count?: number | string }

export function Tabs({ tabs, active, onChange }: { tabs: Tab[]; active: string; onChange: (id: string) => void }) {
  return (
    <div className="tabs" role="tablist">
      {tabs.map((t) => (
        <button key={t.id} role="tab" aria-selected={t.id === active} className={t.id === active ? "active" : undefined} onClick={() => onChange(t.id)}>
          {t.label}{t.count !== undefined && <> <span className="tab-count">{t.count}</span></>}
        </button>
      ))}
    </div>
  );
}

export function FilterSelect({ label, value, options, onChange }: { label: string; value: string; options: string[]; onChange: (v: string) => void }) {
  return (
    <label className="select">
      <span>{label}:</span>
      <select aria-label={label} value={value} onChange={(e) => onChange(e.target.value)}>
        <option>All</option>
        {options.map((o) => <option key={o}>{o}</option>)}
      </select>
      <ChevronDown size={12} />
    </label>
  );
}

export function BulkBar({ count, noun, onClear, children }: { count: number; noun: string; onClear: () => void; children: ReactNode }) {
  if (count === 0) return null;
  return (
    <div className="bulk-bar" role="status">
      <strong>{count} {noun}{count === 1 ? "" : "s"} selected</strong>
      {children}
      <button className="link bulk-clear" onClick={onClear}>Clear selection</button>
    </div>
  );
}

export function QueuePager<T>({ p, total, noun, pageSize, onPage }: { p: Page<T>; total: number | string; noun: string; pageSize: number; onPage: (n: number) => void }) {
  return (
    <div className="table-foot">
      <span>Showing {p.start}–{p.end} of {total} {noun}</span>
      <div className="pager">
        <span className="rows-per-page">Rows per page: {pageSize}</span>
        <button aria-label="Previous page" disabled={p.page <= 1} onClick={() => onPage(p.page - 1)}><ChevronLeft size={13} /></button>
        {Array.from({ length: p.pageCount }, (_, i) => i + 1).map((n) => (
          <button key={n} className={n === p.page ? "current" : undefined} aria-current={n === p.page ? "page" : undefined} onClick={() => onPage(n)}>{n}</button>
        ))}
        <button aria-label="Next page" disabled={p.page >= p.pageCount} onClick={() => onPage(p.page + 1)}><ChevronRight size={13} /></button>
      </div>
    </div>
  );
}

const sevClass = { Critical: "critical", High: "high", Medium: "medium", Low: "low" } as const;

export function SeverityPill({ level }: { level: keyof typeof sevClass }) {
  return <span className={`sev ${sevClass[level]}`}><span className="dot" />{level}</span>;
}

export function Assignee({ name }: { name: string | null }) {
  if (!name) return <span className="muted">Unassigned</span>;
  const init = name.replace(".", "").split(" ").map((w) => w[0]).join("");
  return <span className="analyst"><span className="mini-avatar initials">{init}</span>{name}</span>;
}

const statusClass: Record<string, string> = {
  Escalated: "escalated", New: "new", "In review": "review", "In progress": "review",
  "Pending info": "pending", "Pending approval": "approval",
  Flagged: "escalated", "On hold": "pending", Cleared: "cleared", "EDD required": "escalated", "Documents due": "pending",
  "Review due": "unassigned", Verified: "cleared", Draft: "pending", Approved: "approval", Submitted: "review",
  Accepted: "cleared", Filed: "cleared", Disabled: "unassigned", Active: "cleared", Testing: "approval", Success: "cleared", Denied: "escalated", Failed: "escalated", Pending: "pending",
  "Active in production": "cleared", "Shadow testing": "approval", Closed: "cleared",
};

export function StatusPill({ status }: { status: string }) {
  return <span className={`status ${statusClass[status]}`}><span className="dot" />{status}</span>;
}

export function AlertLoadNotice({ load, noun, demo }: { load?: Load<unknown>; noun: string; demo: boolean }) {
  if (load?.status === "error" && !demo) return <p className="card" role="alert">{load.error.message}</p>;
  if (!demo && load?.status !== "loading") return null;
  return (
    <p className="card-sub" role="status">
      {demo && <span className="pill teal">Demo data</span>}
      {load?.status === "loading" && <> Loading {noun}…</>}
      {load?.status === "error" && <> Live {noun} unavailable. Demo records are read-only.</>}
    </p>
  );
}

export function useAlertEdits() {
  const [updated, setUpdated] = useState<Record<string, AlertOut>>({});
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const saving = useRef(false);

  async function save(ids: string[], patch: AlertPatch): Promise<boolean> {
    if (saving.current || ids.length === 0) return false;
    saving.current = true;
    setBusy(true);
    setError("");
    const failures: string[] = [];
    for (const id of ids) {
      try {
        const alert = await patchAlert(id, patch);
        setUpdated((previous) => ({ ...previous, [id]: alert }));
      } catch (e) {
        failures.push(`${id}: ${e instanceof Error ? e.message : "Save failed."}`);
      }
    }
    setError(failures.join(" "));
    setBusy(false);
    saving.current = false;
    return failures.length === 0;
  }

  return { updated, error, busy, save };
}

export function AlertNote({ busy, onSave, label = "Add note" }: {
  busy: boolean; onSave: (note: string) => Promise<boolean>; label?: string;
}) {
  const [open, setOpen] = useState(false);
  const [note, setNote] = useState("");
  const [saved, setSaved] = useState(false);
  if (!open) return (
    <>
      <button className="btn small" disabled={busy} onClick={() => { setOpen(true); setSaved(false); }}>{label}</button>
      {saved && <span role="status">Note saved</span>}
    </>
  );
  return (
    <form className="table-actions" onSubmit={async (event) => {
      event.preventDefault();
      const text = note.trim();
      if (text && await onSave(text)) {
        setNote("");
        setOpen(false);
        setSaved(true);
      }
    }}>
      <textarea className="search" aria-label="Triage note" placeholder="Enter a note" value={note} onChange={(event) => setNote(event.target.value)} disabled={busy} autoFocus />
      <button className="btn primary small" type="submit" disabled={busy || !note.trim()}>Save note</button>
      <button className="btn small" type="button" disabled={busy} onClick={() => setOpen(false)}>Cancel</button>
    </form>
  );
}
