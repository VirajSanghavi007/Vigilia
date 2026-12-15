import { useState, type FormEvent, type ReactNode } from "react";
import { Bell, Building2, Calendar, ChevronDown, Globe, Monitor, Moon, Plus, RefreshCw, Search, Sun, X } from "lucide-react";
import { Link, useNavigate } from "react-router-dom";
import { formatDay, searchLedger, type SearchHit } from "../lib/analyticsApi";
import { LedgerApiError, isIdQuery } from "../lib/ledgerApi";
import { DEFAULT_SCOPE, MIN_SCORES, RANGES, UNITS, extraCount, isDefaultScope, type RangeId } from "../lib/scope";
import { THEME_PREFS, type ThemePref } from "../lib/theme";
import { paths } from "../routes";
import { useAgo, useLedgerMeta } from "./LedgerMeta";
import { useScope } from "./ScopeContext";
import { useTheme } from "./useTheme";

interface Props {
  title?: string;
  subtitle?: string;
  /** Red pill next to the title, e.g. "7 SLA breaches". */
  pill: string;
  /** Teal for neutral states ("Loading", "Relationship view"); red for counts that need action. */
  pillTone?: "red" | "teal";
  /** Account and admin pages: breadcrumb trail under the workspace name instead of filters. */
  crumb?: string;
  /** Replaces the date/unit/jurisdiction filter row, e.g. a loading status line. */
  meta?: ReactNode;
  /** Fallback when rendered outside the shell; inside it the live "Last refreshed" is shown. */
  refreshedMinsAgo?: number;
  /** When omitted the search box is the global ledger ID search (queue pages pass their own). */
  query?: string;
  onQuery?: (q: string) => void;
  /**
   * Options for the workspace filters. Only pages whose data the filters
   * apply to pass these; the rest show just the refresh status, so no
   * control on screen is a dead end.
   */
  scopeOptions?: ScopeFilterOptions;
}

export type ScopeFilterOptions = {
  jurisdictions: string[];
  typologies: string[];
  /** Ledger pages: units the API offers, generic date labels, and no alert-only filters. */
  units?: string[];
  ledger?: boolean;
};

const LEDGER_RANGE_LABELS: Record<RangeId, string> = { today: "Latest day", "7d": "Last 7 days", mtd: "Month to date" };

const themeIcon = { light: Sun, dark: Moon, system: Monitor };
const themeName = { light: "Light", dark: "Dark", system: "System" };

export function Header({
  title = "Financial Crime Overview",
  subtitle = "Monitoring posture and investigation workload across all business units",
  pill, pillTone = "red", crumb, meta, refreshedMinsAgo, query, onQuery, scopeOptions,
}: Props) {
  const [theme, setTheme] = useTheme();
  const next: ThemePref = THEME_PREFS[(THEME_PREFS.indexOf(theme) + 1) % THEME_PREFS.length];
  const ThemeIcon = themeIcon[theme];
  const refreshed = <Freshness fallbackMins={refreshedMinsAgo} />;

  return (
    <header className="header">
      {crumb && (
        <nav className="crumbs" aria-label="Breadcrumb">
          <span>Vigilia AML Operations</span><span aria-hidden>/</span><span aria-current="page">{crumb}</span>
          <span className="pill teal">Production</span>
        </nav>
      )}
      <div className="header-top">
        <div>
          <h1>
            {title}
            <span className={`sla-pill ${pillTone}`}><span className="dot" />{pill}</span>
          </h1>
          <p className="subtitle">{subtitle}</p>
        </div>
        <div className="header-actions">
          {onQuery ? (
            <label className="search">
              <Search size={14} />
              <input placeholder="Search case or customer" aria-label="Search alerts" value={query} onChange={(e) => onQuery(e.target.value)} />
              <kbd>⌘K</kbd>
            </label>
          ) : <GlobalSearch />}
          <button className="icon-btn" aria-label={`Theme: ${themeName[theme]}. Switch to ${themeName[next]}`} title={`Theme: ${themeName[theme]}`} onClick={() => setTheme(next)}>
            <ThemeIcon size={15} />
          </button>
          <Link className="icon-btn" to={paths.notifications} aria-label="Notifications"><Bell size={15} /></Link>
        </div>
      </div>
      {crumb ? (
        <p className="header-meta">September 28, 2026 · All audit times UTC</p>
      ) : meta ?? (scopeOptions ? <ScopeFilters {...scopeOptions} refreshed={refreshed} /> : <div className="filters">{refreshed}</div>)}
    </header>
  );
}

/** "Data as of" (newest ledger day) and "Last refreshed", ticking every 30 s, with a refresh button. */
function Freshness({ fallbackMins }: { fallbackMins?: number }) {
  const meta = useLedgerMeta();
  const ago = useAgo(meta?.refreshedAt ?? 0);
  if (!meta) {
    return <span className="refreshed"><span className="dot green" />Data refreshed {fallbackMins ?? 0} min ago</span>;
  }
  const o = meta.options;
  const asOf = o.status === "ok" ? o.data.as_of : null;
  const status = o.status === "error" ? "Ledger unavailable" : o.status === "loading" ? "Loading ledger"
    : asOf ? `Data as of ${formatDay(asOf)}` : "Ledger is empty";
  return (
    <span className="refreshed">
      <span className={`dot ${o.status === "error" ? "red" : "green"}`} />
      {status} · Last refreshed {ago}
      <button type="button" className="icon-btn tiny" aria-label="Refresh data" title="Refresh data" onClick={meta.refresh}><RefreshCw size={12} /></button>
    </span>
  );
}

const hitPath = (h: SearchHit) =>
  `${h.kind === "customer" ? paths.customers : paths.transactions}?q=${encodeURIComponent(h.id)}`;

/**
 * Global search: one transaction, account or customer ID, looked up on
 * Enter through /v1/search. One hit opens it; several are listed. Names
 * are not searchable yet (ROADMAP 14.1).
 */
function GlobalSearch() {
  const navigate = useNavigate();
  const [q, setQ] = useState("");
  const [result, setResult] = useState<{ q: string; hits: SearchHit[] } | { q: string; error: string } | null>(null);
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    const term = q.trim();
    if (!term) return setResult(null);
    if (!isIdQuery(term)) return setResult({ q: term, error: "IDs only for now: type a transaction, account or customer ID." });
    try {
      const { items } = await searchLedger(term);
      if (items.length === 1) {
        setResult(null);
        navigate(hitPath(items[0]));
        return;
      }
      setResult({ q: term, hits: items });
    } catch (err) {
      setResult({ q: term, error: err instanceof LedgerApiError ? err.message : "Search failed." });
    }
  };
  return (
    <form className="search global-search" role="search" onSubmit={(e) => void submit(e)}>
      <Search size={14} />
      <input placeholder="Transaction, account or customer ID" aria-label="Global search" value={q}
        onChange={(e) => { setQ(e.target.value); setResult(null); }}
        onKeyDown={(e) => { if (e.key === "Escape") setResult(null); }} />
      <kbd>Enter</kbd>
      {result && (
        <div className="filter-pop search-pop" role="region" aria-label="Search results">
          {"error" in result ? <p className="empty">{result.error}</p>
            : result.hits.length === 0 ? <p className="empty">Nothing in the ledger has ID {result.q}.</p>
            : (
              <ul className="checklist">
                {result.hits.map((h) => (
                  <li key={`${h.kind}-${h.id}`}><Link to={hitPath(h)} onClick={() => setResult(null)}>{h.label}</Link></li>
                ))}
              </ul>
            )}
        </div>
      )}
    </form>
  );
}

function ScopeFilters({ jurisdictions, typologies, units = UNITS, ledger = false, refreshed }: ScopeFilterOptions & { refreshed: ReactNode }) {
  const { scope, setScope } = useScope();
  const [open, setOpen] = useState(false);
  const extras = extraCount(scope);

  return (
    <div className="filters">
      <label className="filter">
        <Calendar size={13} />
        <select aria-label="Date range" value={scope.range} onChange={(e) => setScope({ ...scope, range: e.target.value as RangeId })}>
          {RANGES.map((r) => <option key={r.id} value={r.id}>{ledger ? LEDGER_RANGE_LABELS[r.id] : r.label}</option>)}
        </select>
        <ChevronDown size={13} />
      </label>
      <label className="filter">
        <Building2 size={13} />
        <select aria-label="Business unit" value={scope.unit} onChange={(e) => setScope({ ...scope, unit: e.target.value })}>
          <option value="All">All business units</option>
          {units.map((u) => <option key={u}>{u}</option>)}
          {scope.unit !== "All" && !units.includes(scope.unit) && <option>{scope.unit}</option>}
        </select>
        <ChevronDown size={13} />
      </label>
      <label className="filter">
        <Globe size={13} />
        <select aria-label="Jurisdiction" value={scope.jurisdiction} onChange={(e) => setScope({ ...scope, jurisdiction: e.target.value })}>
          <option value="All">All jurisdictions</option>
          {jurisdictions.map((j) => <option key={j}>{j}</option>)}
          {scope.jurisdiction !== "All" && !jurisdictions.includes(scope.jurisdiction) && <option>{scope.jurisdiction}</option>}
        </select>
        <ChevronDown size={13} />
      </label>
      {!ledger && <div className="filter-more">
        <button className={`filter${open ? " on" : ""}`} aria-expanded={open} onClick={() => setOpen(!open)}>
          More filters{extras > 0 && <span className="count-badge">{extras}</span>}<Plus size={13} />
        </button>
        {open && (
          <div className="filter-pop" role="group" aria-label="More filters">
            <label className="field">
              <span className="field-label">Typology</span>
              <select aria-label="Typology" value={scope.typology} onChange={(e) => setScope({ ...scope, typology: e.target.value })}>
                <option value="All">Any typology</option>
                {typologies.map((t) => <option key={t}>{t}</option>)}
              </select>
            </label>
            <label className="field">
              <span className="field-label">Minimum risk score</span>
              <select aria-label="Minimum risk score" value={scope.minScore} onChange={(e) => setScope({ ...scope, minScore: Number(e.target.value) })}>
                <option value={0}>Any score</option>
                {MIN_SCORES.map((m) => <option key={m} value={m}>{m}+</option>)}
              </select>
            </label>
            <button className="btn small" onClick={() => setOpen(false)}>Done</button>
          </div>
        )}
      </div>}
      {!ledger && scope.typology !== "All" && (
        <span className="filter-chip">Typology: {scope.typology}
          <button aria-label="Remove typology filter" onClick={() => setScope({ ...scope, typology: "All" })}><X size={11} /></button>
        </span>
      )}
      {!ledger && scope.minScore > 0 && (
        <span className="filter-chip">Score {scope.minScore}+
          <button aria-label="Remove score filter" onClick={() => setScope({ ...scope, minScore: 0 })}><X size={11} /></button>
        </span>
      )}
      {!isDefaultScope(scope) && <button className="link" onClick={() => setScope(DEFAULT_SCOPE)}>Reset filters</button>}
      {refreshed}
    </div>
  );
}
