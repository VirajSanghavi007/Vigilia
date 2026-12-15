// Server-backed table state for the ledger pages. The API pages with keyset
// cursors (no offsets, no page numbers), so the hook keeps the cursor of every
// page visited: Next pushes the server's next_cursor, Previous steps back.
// Any change of query `key` (filters, search, sort) starts again at page 1.
import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { LedgerApiError, type Page } from "../lib/ledgerApi";

export type Load<T> =
  | { status: "loading" }
  | { status: "ok"; data: T }
  | { status: "error"; error: LedgerApiError };

function asApiError(e: unknown): LedgerApiError {
  return e instanceof LedgerApiError ? e : new LedgerApiError(0, e instanceof Error ? e.message : String(e));
}

/** One request per `key`; stale responses (an older key) are aborted and ignored. */
export function useApi<T>(key: string, fetcher: (signal: AbortSignal) => Promise<T>): Load<T> {
  const [state, setState] = useState<{ key: string; load: Load<T> }>({ key, load: { status: "loading" } });
  useEffect(() => {
    const ctl = new AbortController();
    setState({ key, load: { status: "loading" } });
    fetcher(ctl.signal).then(
      (data) => { if (!ctl.signal.aborted) setState({ key, load: { status: "ok", data } }); },
      (e: unknown) => { if (!ctl.signal.aborted) setState({ key, load: { status: "error", error: asApiError(e) } }); },
    );
    return () => ctl.abort();
    // fetcher is rebuilt every render; key captures everything it depends on
  }, [key]);
  return state.key === key ? state.load : { status: "loading" };
}

export function useCursorPages<T>(key: string, pageSize: number, fetchPage: (cursor: string | null, signal: AbortSignal) => Promise<Page<T>>) {
  const [nav, setNav] = useState<{ key: string; cursors: (string | null)[]; index: number }>({ key, cursors: [null], index: 0 });
  const current = nav.key === key ? nav : { key, cursors: [null], index: 0 };
  const cursor = current.cursors[current.index];
  const load = useApi(`${key}|${current.index}|${cursor ?? ""}`, (signal) => fetchPage(cursor, signal));
  const page = load.status === "ok" ? load.data : null;
  const start = current.index * pageSize + 1;

  return {
    load,
    items: page?.items ?? [],
    index: current.index,
    start,
    end: start + (page?.items.length ?? 0) - 1,
    hasPrev: current.index > 0,
    hasNext: Boolean(page?.next_cursor),
    next: () => {
      if (!page?.next_cursor) return;
      setNav({ key, cursors: [...current.cursors.slice(0, current.index + 1), page.next_cursor], index: current.index + 1 });
    },
    prev: () => { if (current.index > 0) setNav({ ...current, index: current.index - 1 }); },
  };
}

/**
 * An ID search box seeded from `?q=` in the URL, so the header's global
 * search can open a page already searched. A new `?q=` (searching again while
 * on the page) replaces what is typed; typing does not touch the URL.
 */
export function useUrlSearch(): [string, (q: string) => void] {
  const [params] = useSearchParams();
  const fromUrl = params.get("q") ?? "";
  const [q, setQ] = useState(fromUrl);
  useEffect(() => { setQ(fromUrl); }, [fromUrl]);
  return [q, setQ];
}
