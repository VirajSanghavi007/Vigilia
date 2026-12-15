// Shell-wide ledger metadata: the scope options the API offers (units and
// jurisdictions that exist, "data as of"), when the ledger panels were last
// refreshed, and a refresh() that refetches every panel. Panels put `nonce`
// in their request key, so bumping it reloads them all at once.
import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { fetchScopeOptions, refreshedAgo, type ScopeOptionsOut } from "../lib/analyticsApi";
import { ledgerClock } from "../lib/alertsApi";
import { useApi, type Load } from "./useLedger";

type Value = {
  options: Load<ScopeOptionsOut>;
  nonce: number;
  refreshedAt: number;
  refresh: () => void;
};

const Ctx = createContext<Value | null>(null);

export function LedgerMetaProvider({ children }: { children: ReactNode }) {
  const [state, setState] = useState(() => ({ nonce: 0, refreshedAt: Date.now() }));
  const options = useApi(`scope-options|${state.nonce}`, fetchScopeOptions);
  const refresh = useCallback(() => setState((s) => ({ nonce: s.nonce + 1, refreshedAt: Date.now() })), []);
  const value = useMemo(() => ({ options, ...state, refresh }), [options, state, refresh]);
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

/** Null outside the provider (a component rendered on its own in a test). */
export const useLedgerMeta = () => useContext(Ctx);

export function useLedgerNow(): number {
  const meta = useContext(Ctx);
  return ledgerClock(meta?.options.status === "ok" ? meta.options.data.as_of : null);
}

/** "N min ago" for `since`, re-rendered every 30 s so it keeps counting. */
export function useAgo(since: number, everyMs = 30_000): string {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    setNow(Date.now());
    const id = setInterval(() => setNow(Date.now()), everyMs);
    return () => clearInterval(id);
  }, [since, everyMs]);
  return refreshedAgo(Math.max(0, now - since));
}
