import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { MemoryRouter } from "react-router-dom";
import App from "../../src/App";
import { alertPath } from "../../src/routes";
import { installFakeAlertsApi, makeAlert } from "../fakeAlertsApi";

// Real App + real ops mock data (Transactions, Customers, Audit log and
// Profile read the API: see ledger-pages and auth-audit-pages tests): tabs, filters, search, sort, selection,
// detail panels and the Settings/Profile save bar wired together.

async function open(page: RegExp) {
  const user = userEvent.setup();
  render(<MemoryRouter><App /></MemoryRouter>);
  await user.click(screen.getByRole("link", { name: page }));
  return user;
}
const region = (name: string) => screen.getByRole("region", { name });
const rows = (name: string) => within(region(name)).getAllByRole("row").slice(1);
const cellText = (name: string, col: number) => rows(name).map((r) => within(r).getAllByRole("cell")[col].textContent);
const footer = (name: string) => within(region(name)).getByText(/^Showing/).textContent;

describe("investigators", () => {
  const D = "Assignment & escalation desk";

  beforeEach(() => {
    installFakeAlertsApi([
      makeAlert({ id: "ALT-000101", severity: "critical", score: 95, assignee: null, due_at: "2026-03-06T12:00:00Z" }),
      makeAlert({ id: "ALT-000102", severity: "high", score: 82, assignee: "amina", due_at: "2026-03-08T12:00:00Z" }),
      makeAlert({ id: "ALT-000103", severity: "medium", score: 65, assignee: "amina", due_at: "2026-03-06T08:00:00Z" }),
      makeAlert({ id: "ALT-000104", severity: "low", score: 40, assignee: "ben", status: "closed", due_at: "2026-03-06T08:00:00Z" }),
    ], "2026-03-06");
  });

  afterEach(() => vi.unstubAllGlobals());

  it("puts late unassigned critical work first and offers Assign only to unowned rows", async () => {
    await open(/Investigators/);
    await within(region("Amina Patel")).findByText("2 alerts");
    expect(screen.queryByText("Demo data")).not.toBeInTheDocument();
    expect(cellText(D, 0)[0]).toContain("ALT-000101");
    for (const r of rows(D)) {
      const owner = within(r).getAllByRole("cell")[3].textContent ?? "";
      const id = /^[A-Z]+-\d+/.exec(within(r).getAllByRole("cell")[0].textContent ?? "")?.[0] ?? "";
      if (owner.startsWith("Unassigned")) expect(within(r).getByRole("button", { name: "Assign" })).toBeInTheDocument();
      else expect(within(r).getByRole("link", { name: `Review ${id}` })).toHaveAttribute("href", alertPath(id));
    }
    expect(within(region("Amina Patel")).getByText("1 breach")).toHaveClass("delta", "bad");
    expect(within(region("Ben Chen")).getByText("0 breaches")).toHaveClass("delta", "good");
    expect(within(region("Ben Chen")).getByText("0 alerts")).toBeInTheDocument();
    expect(within(region("Ben Chen")).getByText("1 alert")).toBeInTheDocument();
  });

  it("filters by owner and explains the archived completed tab", async () => {
    const user = await open(/Investigators/);
    await within(region("Amina Patel")).findByText("2 alerts");
    await user.selectOptions(screen.getByLabelText("Owner"), "amina");
    expect(rows(D)).toHaveLength(2);
    for (const r of rows(D)) expect(within(r).getAllByRole("cell")[3]).toHaveTextContent("amina");
    await user.click(screen.getByRole("tab", { name: "Completed 1" }));
    expect(within(region(D)).getByText(/archived in the audit log/)).toBeInTheDocument();
  });
});

describe("reports", () => {
  const R = "Regulatory report register";
  const S = "Selected report";

  it("orders open work first and moves the stepper with the opened report", async () => {
    const user = await open(/Reports/);
    expect(cellText(R, 0)[0]).toContain("SAR-2026-0148");
    expect(footer(R)).toBe("Showing 1–6 of 40 reports · September 2026");
    const step = () => within(region(S)).queryByRole("listitem", { current: "step" });
    expect(step()).toHaveTextContent("2 Narrative");
    expect(within(region(S)).getByText("8 evidence files")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Open SAR-2026-0147" }));
    expect(within(region(S)).getByRole("heading", { name: /SAR-2026-0147/ })).toBeInTheDocument();
    expect(step()).toHaveTextContent("3 Approval");
    await user.click(screen.getByRole("button", { name: "Open SAR-2026-0144" }));
    expect(step()).toBeNull();
    expect(within(region(S)).getAllByRole("listitem").filter((li) => li.classList.contains("done"))).toHaveLength(4);
  });

  it("groups Submitted and Accepted under Filed", async () => {
    const user = await open(/Reports/);
    await user.click(screen.getByRole("tab", { name: "Filed 28" }));
    expect(cellText(R, 0).map((t) => t?.slice(0, 13))).toEqual(["CTR-2026-0082", "SAR-2026-0144"]);
  });
});

describe("rules & models", () => {
  const L = "Detection rule library";

  it("keeps stored priority order and flags rising false positives", async () => {
    const user = await open(/Rules & models/);
    const order = () => cellText(L, 0).map((t) => t?.slice(0, 6));
    const first = order();
    expect(first[0]).toBe("TM-014");
    expect(screen.getByText("+0.8 pts", { selector: ".entity-meta" })).toHaveClass("bad");
    expect(screen.getByText(/design mock data/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /Priority: Highest first/ }));
    expect(order()).toEqual([...first].reverse());
  });

  it("configures the selected rule from the Action column", async () => {
    const user = await open(/Rules & models/);
    expect(within(region("Selected rule")).getByText("Velocity anomaly · Version 12")).toBeInTheDocument();
    const row = rows(L).find((r) => r.textContent?.startsWith("SC-003"))!;
    await user.click(within(row).getByRole("button", { name: /Configure/ }));
    expect(within(region("Selected rule")).getByRole("heading", { name: /SC-003/ })).toBeInTheDocument();
    expect(within(region("Selected rule")).queryByText("Velocity anomaly · Version 12")).not.toBeInTheDocument();
  });

  it("shows only shadow rules under change requests", async () => {
    const user = await open(/Rules & models/);
    await user.click(screen.getByRole("tab", { name: "Change requests 2" }));
    expect(cellText(L, 0)).toEqual([expect.stringContaining("TM-041")]);
    expect(within(rows(L)[0]).getByRole("button", { name: /Review test/ })).toBeInTheDocument();
    await user.selectOptions(screen.getByLabelText("Type"), "Screening");
    expect(within(region(L)).getByText("No rules match these filters")).toBeInTheDocument();
    await user.click(screen.getByRole("tab", { name: /^Models/ }));
    expect(within(region(L)).getByText(/Model monitoring card/)).toBeInTheDocument();
  });
});

describe("settings and profile", () => {
  const W = "Changes apply across this workspace";
  const saveButtons = (bar: string) => within(region(bar)).getAllByRole("button");

  it("keeps the save bar visible, enabling it only while edits differ, and Cancel restores them", async () => {
    const user = await open(/Settings/);
    expect(within(region(W)).getByText("All changes saved")).toBeInTheDocument();
    for (const b of saveButtons(W)) expect(b).toBeDisabled();
    const digest = screen.getByRole("switch", { name: "Daily operations digest" });
    await user.click(digest);
    expect(within(region(W)).getByText("Unsaved changes")).toBeInTheDocument();
    for (const b of saveButtons(W)) expect(b).toBeEnabled();
    await user.click(digest);
    expect(within(region(W)).getByText("All changes saved")).toBeInTheDocument();
    await user.click(digest);
    await user.click(screen.getByRole("button", { name: "Cancel" }));
    expect(digest).not.toBeChecked();
    expect(within(region(W)).getByText("All changes saved")).toBeInTheDocument();
  });

  it("saves workspace edits as the new baseline and keeps security controls locked", async () => {
    const user = await open(/Settings/);
    const name = screen.getByLabelText("Workspace name");
    await user.clear(name);
    await user.type(name, "Vigilia AML EU");
    await user.click(screen.getByRole("button", { name: "Save changes" }));
    expect(name).toHaveValue("Vigilia AML EU");
    expect(within(region(W)).getByText("All changes saved")).toBeInTheDocument();
    expect(screen.getByRole("switch", { name: "Four-eyes approval for sensitive actions" })).toBeDisabled();
    expect(screen.getByRole("switch", { name: "Require multi-factor authentication" })).toBeDisabled();
    expect(screen.getByLabelText("Audit retention period")).toBeDisabled();
    expect(within(screen.getByRole("navigation", { name: "On this page" })).getAllByRole("link").map((a) => a.getAttribute("href")))
      .toEqual(["#general", "#security", "#notifications", "#audit"]);
  });

});

describe("workspace loading", () => {
  it("marks the steps before the current stage complete and the rest waiting", () => {
    render(<MemoryRouter initialEntries={["/loading"]}><App /></MemoryRouter>);
    const steps = within(region("Connecting your workspace")).getAllByRole("listitem");
    expect(steps.map((s) => s.className)).toEqual(["done", "active", "todo", "todo"]);
    expect(steps[1]).toHaveAttribute("aria-current", "step");
    expect(steps[0]).toHaveTextContent("Complete");
    expect(steps[1]).toHaveTextContent("In progress");
    expect(steps[3]).toHaveTextContent("Waiting");
    expect(screen.getByText(/Stage 2 of 4 · Connect data sources/)).toBeInTheDocument();
    expect(region("Transaction analytics preview")).toHaveAttribute("aria-busy", "true");
    expect(within(region("Workspace guide")).getAllByRole("link").map((a) => a.getAttribute("href")))
      .toEqual(["/customers", "/investigations", "/transactions", "/cases"]);
  });
});

describe("header pills", () => {
  it.each([
    [/Transactions/, "Live ledger"], [/Customers/, "Live ledger"], [/Investigators/, "2 cases awaiting assignment"],
    [/Reports/, "2 filings due today"], [/Rules & models/, "2 changes pending approval"], [/Audit log/, "Append-only · hash-chained"],
    [/Settings/, "Workspace configuration"], [/^Profile$/, "Personal account"], [/Transaction analytics/, "Memgraph · Claude"],
  ])("%s shows its Figma pill", async (nav, pill) => {
    await open(nav);
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent(pill);
  });
});
