import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { MemoryRouter } from "react-router-dom";
import App from "../../src/App";
import { installFakeAlertsApi, makeAlert } from "../fakeAlertsApi";
import { TEST_ME } from "../fakeLedgerApi";

afterEach(() => vi.unstubAllGlobals());

const id = "ALT-000123";

function open(path: string) {
  return render(<MemoryRouter initialEntries={[path]}><App /></MemoryRouter>);
}

describe("SLA clock", () => {
  it("measures deadlines from the ledger's last day, not the wall clock", async () => {
    installFakeAlertsApi([makeAlert()], "2026-03-06");
    open("/alerts");
    const row = (await screen.findByText("Acme Trading LLC")).closest("tr")!;
    expect(await within(row).findByText("Due in 10h 22m")).toBeInTheDocument();
    expect(within(row).queryByText(/Breached by/)).not.toBeInTheDocument();
  });
});

describe("alert queue and cases API", () => {
  it("loads the live queue, maps the row, then reflects assignment, escalation and closure", async () => {
    const api = installFakeAlertsApi();
    open("/alerts");
    expect(screen.getByText(/Loading alerts/)).toHaveAttribute("role", "status");
    const row = (await screen.findByText("Acme Trading LLC")).closest("tr")!;
    expect(within(row).getByText("High")).toBeInTheDocument();
    expect(within(row).getByText("$45,230.05")).toBeInTheDocument();
    expect(within(row).getByText(/Breached by/)).toBeInTheDocument();
    expect(screen.queryByText("Demo data")).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Assign to me" }));
    await within(row).findByText(TEST_ME.username);
    fireEvent.click(screen.getByRole("button", { name: "Escalate" }));
    await within(row).findByText("Escalated");
    expect(screen.getByRole("link", { name: `View case ${id}` })).toHaveAttribute("href", `/cases/${id}`);
    fireEvent.click(screen.getByRole("button", { name: "Close" }));
    await waitFor(() => expect(row).not.toBeInTheDocument());
    fireEvent.click(screen.getByRole("tab", { name: "Closed 1" }));
    expect(within(screen.getByRole("region", { name: "Investigation queue" })).getByText("Acme Trading LLC")).toBeInTheDocument();
    expect(api.calls.filter((call) => call.method === "PATCH").map((call) => call.patch)).toEqual([
      { assignee: TEST_ME.username }, { status: "escalated" }, { status: "closed" },
    ]);
  });

  it.each([401, 503, 0])("keeps the queue usable with demo records on response %s", async (status) => {
    const api = installFakeAlertsApi();
    api.fail.set("GET /v1/alerts", status);
    open("/alerts");
    await screen.findByText(/Live alerts unavailable/);
    expect(screen.getByText("Demo data")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Review ALT-92841" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Assign to me" })).toBeDisabled();
    expect(api.calls.every((call) => call.method === "GET")).toBe(true);
  });

  it("falls back when the development proxy cannot connect to the backend", async () => {
    const api = installFakeAlertsApi();
    api.fetch.mockResolvedValueOnce(new Response(null, { status: 500, headers: { "content-type": "text/plain" } }));
    open("/alerts");
    await screen.findByText(/Live alerts unavailable/);
    expect(screen.getByRole("link", { name: "Review ALT-92841" })).toBeInTheDocument();
  });

  it("shows non-fallback errors and distinguishes a successful empty register", async () => {
    const api = installFakeAlertsApi([]);
    api.fail.set("GET /v1/alerts", 500);
    const first = open("/alerts");
    expect(await screen.findByRole("alert")).toHaveTextContent("Test failure (500)");
    expect(screen.queryByText("Demo data")).not.toBeInTheDocument();
    first.unmount();
    api.fail.clear();
    open("/alerts");
    expect(await screen.findByText("No alerts match these filters")).toBeInTheDocument();
    expect(screen.queryByText("Demo data")).not.toBeInTheDocument();
  });

  it("keeps successful rows after a bulk save partially fails", async () => {
    const otherId = "ALT-000124";
    const api = installFakeAlertsApi([makeAlert(), makeAlert({ id: otherId, customer_name: "Other customer" })]);
    api.fail.set(`PATCH /v1/alerts/${otherId}`, 503);
    open("/alerts");
    await screen.findByRole("link", { name: `Review ${id}` });
    fireEvent.click(screen.getByRole("checkbox", { name: "Select page" }));
    fireEvent.click(screen.getByRole("button", { name: "Escalate" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(`${otherId}: Test failure (503)`);
    const queue = screen.getByRole("region", { name: "Investigation queue" });
    expect(within(within(queue).getByText("Acme Trading LLC").closest("tr")!).getByText("Escalated")).toBeInTheDocument();
    expect(within(within(queue).getByText("Other customer").closest("tr")!).getByText("New")).toBeInTheDocument();
  });

  it("lists only escalated alerts as cases and opens the matching case detail", async () => {
    const api = installFakeAlertsApi([
      makeAlert({ status: "escalated" }), makeAlert({ id: "ALT-000127", customer_name: "Unescalated customer" }),
    ]);
    open("/cases");
    fireEvent.click(await screen.findByRole("link", { name: `Review ${id}` }));
    expect(await screen.findByRole("region", { name: "Case summary" })).toHaveTextContent("Acme Trading LLC");
    expect(screen.getByRole("link", { name: `View alert ${id}` })).toHaveAttribute("href", `/alerts/${id}`);
    expect(api.calls[0].url.searchParams.get("status")).toBe("escalated");
    fireEvent.click(screen.getByRole("button", { name: "Close" }));
    expect(await screen.findByText("No cases match these filters")).toBeInTheDocument();
    expect(api.calls.find((call) => call.method === "PATCH")?.patch).toEqual({ status: "closed" });
  });

  it("shows demo cases when the case register is unavailable", async () => {
    const api = installFakeAlertsApi();
    api.fail.set("GET /v1/alerts", 503);
    open("/cases");
    await screen.findByText(/Live cases unavailable/);
    expect(screen.getByText("Demo data")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Review AML-4821" })).toBeInTheDocument();
  });
});

describe("alert detail API", () => {
  it("loads flagged transactions and preserves a note when saving fails", async () => {
    const api = installFakeAlertsApi();
    open(`/alerts/${id}`);
    expect(await screen.findByRole("region", { name: "Flagged transactions" })).toHaveTextContent("1001");
    fireEvent.click(screen.getByRole("button", { name: "Add note" }));
    const note = screen.getByRole("textbox", { name: "Triage note" });
    fireEvent.change(note, { target: { value: "  Verified against the flagged transactions.  " } });
    api.fail.set(`PATCH /v1/alerts/${id}`, 400);
    fireEvent.click(screen.getByRole("button", { name: "Save note" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Test failure (400)");
    expect(note).toHaveValue("  Verified against the flagged transactions.  ");
    api.fail.clear();
    fireEvent.click(screen.getByRole("button", { name: "Save note" }));
    expect(await screen.findByText("Note saved")).toBeInTheDocument();
    expect(api.calls.at(-1)?.patch).toEqual({ note: "Verified against the flagged transactions." });
  });

  it.each([
    ["alerts", "ALT-92841", "Alert"], ["cases", "AML-4821", "Case"],
  ])("offers existing demo detail records if live %s are unavailable", async (page, demoId, noun) => {
    const api = installFakeAlertsApi();
    api.fail.set(`GET /v1/alerts/${id}`, 503);
    open(`/${page}/${id}`);
    expect(await screen.findByText(`Live ${noun.toLowerCase()} unavailable`)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("link", { name: new RegExp(demoId) }));
    expect(screen.getByRole("heading", { name: new RegExp(`^${noun} ${demoId}`) })).toBeInTheDocument();
    expect(screen.getByText("Demo data")).toBeInTheDocument();
  });

  it.each([["alerts", "ALT-999999", "Alert"], ["cases", id, "Case"]])("shows a missing record on /%s/%s", async (page, recordId, noun) => {
    installFakeAlertsApi();
    open(`/${page}/${recordId}`);
    expect(await screen.findByRole("heading", { name: new RegExp(`^${noun} not found`) })).toBeInTheDocument();
    expect(screen.queryByText("Demo data")).not.toBeInTheDocument();
  });
});
