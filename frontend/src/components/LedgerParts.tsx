// Pieces shared by the API-backed ledger pages (Transactions, Customers).
import { useState, type ReactNode } from "react";
import { ChevronLeft, ChevronRight, Search, X } from "lucide-react";
import { isIdQuery, type LedgerApiError } from "../lib/ledgerApi";
import { Note } from "./OpsParts";
import type { StatCard } from "./QueueParts";

/** Rows per API page. Real data is large, so more than the mock pages' 8. */
export const LEDGER_PAGE_SIZE = 25;

/**
 * Stands in for a value the backend does not produce yet (risk scores, alert
 * status, KYC workflow). Never replaced with an invented number.
 */
export function NotYet({ why }: { why?: string }) {
  return <span className="muted not-yet" title={why}>Not available yet</span>;
}

/** Keyset pager: Previous / Next only, since cursors have no page numbers. */
export function CursorPager({ start, end, total, noun, pageSize, hasPrev, hasNext, onPrev, onNext }: {
  start: number; end: number; total: number | null; noun: string; pageSize: number;
  hasPrev: boolean; hasNext: boolean; onPrev: () => void; onNext: () => void;
}) {
  const of = total === null ? "" : ` of ${total.toLocaleString("en-US")}`;
  return (
    <div className="table-foot">
      <span>{end >= start ? `Showing ${start.toLocaleString("en-US")}–${end.toLocaleString("en-US")}${of} ${noun}` : `No ${noun}`}</span>
      <div className="pager">
        <span className="rows-per-page">Rows per page: {pageSize}</span>
        <button aria-label="Previous page" disabled={!hasPrev} onClick={onPrev}><ChevronLeft size={13} /></button>
        <button aria-label="Next page" disabled={!hasNext} onClick={onNext}><ChevronRight size={13} /></button>
      </div>
    </div>
  );
}

/** The API's failure, with what to do about it. */
export function ApiErrorNote({ error }: { error: LedgerApiError }) {
  return (
    <div role="alert">
      <Note tone="warn">{error.message}{error.hint && <> {error.hint}</>}</Note>
    </div>
  );
}

/** A KPI card for a metric the backend cannot compute yet. */
export function notYetCard(label: string, why: string, icon: ReactNode, tone: StatCard["tone"]): StatCard {
  return { label, value: "Not yet", note: "Not available yet", noteTone: "warn", sub: why, icon, tone };
}

/**
 * Search box for one numeric ID. Applied on Enter (not per keystroke, which
 * would fire a request per digit); clearing the box clears the search at once.
 * Anything that is not an ID is rejected here instead of round-tripping a 400.
 */
export function IdSearch({ label, placeholder, value, onSearch }: {
  label: string; placeholder: string; value: string; onSearch: (q: string) => void;
}) {
  const [draft, setDraft] = useState(value);
  const [invalid, setInvalid] = useState(false);
  const submit = (q: string) => {
    if (q.trim() !== "" && !isIdQuery(q)) { setInvalid(true); return; }
    setInvalid(false);
    onSearch(q.trim());
  };
  return (
    <form className="search grow" role="search" onSubmit={(e) => { e.preventDefault(); submit(draft); }}>
      <Search size={14} />
      <input placeholder={placeholder} aria-label={label} aria-invalid={invalid} value={draft}
        onChange={(e) => { setDraft(e.target.value); if (e.target.value === "") submit(""); }} />
      {invalid && <span className="bad small-note" role="status">Enter a numeric ID</span>}
    </form>
  );
}

/** An active filter that is not one of the toolbar selects (e.g. a customer). */
export function FilterChip({ children, onClear }: { children: ReactNode; onClear: () => void }) {
  return <span className="filter-chip">{children}<button aria-label="Clear filter" onClick={onClear}><X size={11} /></button></span>;
}
