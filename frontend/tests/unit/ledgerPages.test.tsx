// Pure page helpers, the cursor/fetch hooks and the shared ledger parts.
import { act, render, renderHook, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { tierParts, toCustomerQuery } from "../../src/components/CustomersPage";
import { CursorPager, IdSearch, NotYet, notYetCard } from "../../src/components/LedgerParts";
import { narrative, toQuery } from "../../src/components/TransactionsPage";
import { useApi, useCursorPages } from "../../src/components/useLedger";
import { LedgerApiError, type Page } from "../../src/lib/ledgerApi";
import { makeTransactions } from "../fakeLedgerApi";

describe("toQuery", () => {
  const none = { channel: "All", direction: "All", corridor: "All", q: "", customerId: null };
  it("sends nothing for All and an empty search", () => {
    expect(toQuery(none)).toEqual({ channel: undefined, direction: undefined, crossBorder: undefined, customerId: undefined, q: undefined });
  });
  it("maps labels back to API codes", () => {
    expect(toQuery({ channel: "Wire international", direction: "Outbound", corridor: "Cross-border", q: "42", customerId: "7" }))
      .toEqual({ channel: ["wire_international"], direction: "outbound", crossBorder: true, customerId: "7", q: "42" });
    expect(toQuery({ ...none, corridor: "Domestic" }).crossBorder).toBe(false);
  });
});

describe("toCustomerQuery and tierParts", () => {
  it("maps tier and type labels to codes", () => {
    expect(toCustomerQuery({ tier: "All", type: "All", q: "" })).toEqual({ riskTier: undefined, customerType: undefined, q: undefined });
    expect(toCustomerQuery({ tier: "High", type: "MSB", q: "5" })).toEqual({ riskTier: ["high"], customerType: ["msb"], q: "5" });
  });
  it("orders tiers high first and fills missing tiers with 0", () => {
    expect(tierParts({ low: 3, high: 1 }).map((p) => [p.label, p.count])).toEqual([["High", 1], ["Medium", 0], ["Low", 3]]);
  });
});

describe("narrative", () => {
  const [base] = makeTransactions(1);
  it.each([
    [{ direction: "inbound" as const, counterparty_internal: false }, "received $100.05 from external account 9000"],
    [{ direction: "outbound" as const, counterparty_internal: false }, "sent $100.05 to external account 9000"],
    [{ direction: "internal" as const, counterparty_internal: true }, "moved $100.05 to internal account 9000"],
  ])("describes %o", (over, phrase) => {
    expect(narrative({ ...base, ...over })).toContain(phrase);
  });
  it("names the corridor and the UTC time", () => {
    expect(narrative({ ...base, cross_border: true, origin_country: "US", destination_country: "MX" })).toContain("(cross-border, US to MX) on Jan 1, 2026 10:00:00 UTC.");
    expect(narrative({ ...base, cross_border: false, origin_country: "GB" })).toContain("by ach (domestic, GB)");
    expect(narrative({ ...base, customer_type: "msb" })).toMatch(/^Customer 500 \(MSB\)/);
  });
});

describe("useApi", () => {
  it("goes loading -> ok, and refetches only when the key changes", async () => {
    const fetcher = vi.fn(async () => 1);
    const { result, rerender } = renderHook(({ k }) => useApi(k, fetcher), { initialProps: { k: "a" } });
    expect(result.current).toEqual({ status: "loading" });
    await waitFor(() => expect(result.current).toEqual({ status: "ok", data: 1 }));
    rerender({ k: "a" });
    expect(fetcher).toHaveBeenCalledTimes(1);
    rerender({ k: "b" });
    expect(result.current).toEqual({ status: "loading" });
    await waitFor(() => expect(fetcher).toHaveBeenCalledTimes(2));
  });
  it("never renders the old key's data under a new key, not even for one frame", async () => {
    // The effect resets to loading only after the render that sees the new key,
    // so that render must already answer loading, not the previous key's data.
    const seen: [string, unknown][] = [];
    const { rerender } = renderHook(({ k }) => {
      const r = useApi(k, async () => k);
      seen.push([k, r]);
      return r;
    }, { initialProps: { k: "a" } });
    await waitFor(() => expect(seen.at(-1)).toEqual(["a", { status: "ok", data: "a" }]));
    rerender({ k: "b" });
    await waitFor(() => expect(seen.at(-1)).toEqual(["b", { status: "ok", data: "b" }]));
    const stale = seen.filter(([k, r]) => (r as { status: string; data?: string }).status === "ok" && (r as { data: string }).data !== k);
    expect(stale).toEqual([]);
  });
  it("wraps unknown errors and keeps LedgerApiErrors", async () => {
    const { result } = renderHook(() => useApi("x", async () => { throw new Error("boom"); }));
    await waitFor(() => expect(result.current.status).toBe("error"));
    const e = (result.current as { error: LedgerApiError }).error;
    expect([e instanceof LedgerApiError, e.status, e.message]).toEqual([true, 0, "boom"]);
    const api = new LedgerApiError(503, "down", "hint");
    const { result: r2 } = renderHook(() => useApi("y", async () => { throw api; }));
    await waitFor(() => expect(r2.current).toEqual({ status: "error", error: api }));
  });
  it("aborts the old request and ignores its late answer", async () => {
    const signals: AbortSignal[] = [];
    let resolveOld!: (v: string) => void;
    const fetcher = vi.fn((signal: AbortSignal) => { signals.push(signal); return signals.length === 1 ? new Promise<string>((r) => { resolveOld = r; }) : Promise.resolve("new"); });
    const { result, rerender } = renderHook(({ k }) => useApi(k, fetcher), { initialProps: { k: "old" } });
    rerender({ k: "new" });
    await waitFor(() => expect(result.current).toEqual({ status: "ok", data: "new" }));
    expect(signals[0].aborted).toBe(true);
    await act(async () => resolveOld("old"));
    expect(result.current).toEqual({ status: "ok", data: "new" });
  });
});

describe("useCursorPages", () => {
  // Server with 5 items, 2 per page: cursors are offsets as strings.
  const items = ["a", "b", "c", "d", "e"];
  const server = vi.fn(async (cursor: string | null): Promise<Page<string>> => {
    const at = Number(cursor ?? 0);
    return { items: items.slice(at, at + 2), next_cursor: at + 2 < items.length ? String(at + 2) : null };
  });

  it("walks forward on next_cursor, back through visited cursors, and stops at the ends", async () => {
    server.mockClear();
    const { result } = renderHook(() => useCursorPages("k", 2, (c) => server(c)));
    await waitFor(() => expect(result.current.items).toEqual(["a", "b"]));
    expect([result.current.start, result.current.end, result.current.hasPrev, result.current.hasNext]).toEqual([1, 2, false, true]);
    act(() => result.current.prev()); // no-op on page 1
    expect(result.current.index).toBe(0);
    act(() => result.current.next());
    await waitFor(() => expect(result.current.items).toEqual(["c", "d"]));
    act(() => result.current.next());
    await waitFor(() => expect(result.current.items).toEqual(["e"]));
    expect([result.current.start, result.current.end, result.current.hasNext]).toEqual([5, 5, false]);
    act(() => result.current.next()); // no next_cursor: stays
    expect(result.current.index).toBe(2);
    act(() => result.current.prev());
    await waitFor(() => expect(result.current.items).toEqual(["c", "d"]));
    expect(server.mock.calls.map((c) => c[0])).toEqual([null, "2", "4", "2"]);
  });

  it("starts again at page 1 when the key changes", async () => {
    const { result, rerender } = renderHook(({ k }) => useCursorPages(k, 2, (c) => server(c)), { initialProps: { k: "a" } });
    await waitFor(() => expect(result.current.hasNext).toBe(true));
    act(() => result.current.next());
    await waitFor(() => expect(result.current.index).toBe(1));
    rerender({ k: "b" });
    expect([result.current.index, result.current.hasPrev]).toEqual([0, false]);
    await waitFor(() => expect(result.current.items).toEqual(["a", "b"]));
  });

  it("drops forward history when paging on from an earlier page", async () => {
    server.mockClear();
    const { result } = renderHook(() => useCursorPages("k2", 2, (c) => server(c)));
    await waitFor(() => expect(result.current.hasNext).toBe(true));
    act(() => result.current.next());
    await waitFor(() => expect(result.current.items).toEqual(["c", "d"]));
    act(() => result.current.prev());
    await waitFor(() => expect(result.current.items).toEqual(["a", "b"]));
    act(() => result.current.next());
    await waitFor(() => expect(result.current.items).toEqual(["c", "d"]));
    expect(result.current.index).toBe(1);
  });

  it("shows an empty page as no rows (end before start)", async () => {
    const { result } = renderHook(() => useCursorPages("e", 2, async () => ({ items: [], next_cursor: null })));
    await waitFor(() => expect(result.current.load.status).toBe("ok"));
    expect([result.current.start, result.current.end]).toEqual([1, 0]);
  });
});

describe("ledger parts", () => {
  it("NotYet never shows a number and explains itself", () => {
    render(<NotYet why="no model" />);
    expect(screen.getByText("Not available yet")).toHaveAttribute("title", "no model");
  });
  it("notYetCard marks the KPI as unavailable", () => {
    expect(notYetCard("X", "why", null, "red")).toMatchObject({ label: "X", value: "Not yet", note: "Not available yet", noteTone: "warn", sub: "why", tone: "red" });
  });
  it("CursorPager shows the range with or without a total, and No rows", () => {
    const base = { noun: "rows", pageSize: 25, hasPrev: false, hasNext: true, onPrev: () => {}, onNext: () => {} };
    const { rerender } = render(<CursorPager {...base} start={26} end={50} total={1234} />);
    expect(screen.getByText("Showing 26–50 of 1,234 rows")).toBeInTheDocument();
    rerender(<CursorPager {...base} start={1} end={25} total={null} />);
    expect(screen.getByText("Showing 1–25 rows")).toBeInTheDocument();
    rerender(<CursorPager {...base} start={1} end={0} total={0} />);
    expect(screen.getByText("No rows")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Previous page" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Next page" })).toBeEnabled();
  });
  it("IdSearch submits trimmed IDs on Enter, rejects text, and clears at once", async () => {
    const onSearch = vi.fn();
    const user = userEvent.setup();
    render(<IdSearch label="Find" placeholder="" value="" onSearch={onSearch} />);
    const box = screen.getByRole("textbox", { name: "Find" });
    await user.type(box, "12x{Enter}");
    expect(onSearch).not.toHaveBeenCalled();
    expect(screen.getByRole("status")).toHaveTextContent("Enter a numeric ID");
    await user.clear(box);
    expect(onSearch).toHaveBeenLastCalledWith("");
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
    await user.type(box, " 12 {Enter}");
    expect(onSearch).toHaveBeenLastCalledWith("12");
    expect(onSearch).toHaveBeenCalledTimes(2); // typing alone never searches
  });
});
