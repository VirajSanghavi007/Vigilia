import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { MemoryRouter } from "react-router-dom";
import App from "../../src/App";
import { installFakeGovernanceApi } from "../fakeGovernanceApi";

let blobs: Blob[] = [];
let downloads: string[] = [];

beforeEach(() => {
  installFakeGovernanceApi();
  blobs = [];
  downloads = [];
  vi.stubGlobal("URL", Object.assign(URL, {
    createObjectURL: (b: Blob) => { blobs.push(b); return "blob:test"; },
    revokeObjectURL: () => undefined,
  }));
  vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (this: HTMLAnchorElement) {
    if (this.download) downloads.push(this.download);
  });
});

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

async function open(page: RegExp) {
  const user = userEvent.setup();
  render(<MemoryRouter><App /></MemoryRouter>);
  await user.click(screen.getByRole("link", { name: page }));
  return user;
}
const region = (name: string) => screen.getByRole("region", { name });
const notice = () => screen.getByLabelText("Action notices");
const readBlob = (b: Blob) => new Promise<string>((resolve) => {
  const r = new FileReader();
  r.onload = () => resolve(String(r.result));
  r.readAsText(b);
});

describe("export buttons", () => {
  it.each([
    [/Investigators/, "Assignment & escalation desk", "assignments"],
    [/Reports/, "Regulatory report register", "reports"],
    [/Rules & models/, "Detection rule library", "rules"],
  ])("downloads the rows in view as CSV on %s", async (page, table, stem) => {
    const user = await open(page);
    await user.click(within(region(table)).getByRole("button", { name: "Export" }));
    expect(downloads).toHaveLength(1);
    expect(downloads[0]).toMatch(new RegExp(`^vigilia-${stem}-\\d{4}-\\d{2}-\\d{2}\\.csv$`));
    const text = await readBlob(blobs[0]);
    expect(text.split("\r\n")[0]).toContain("id");
    expect(text.split("\r\n").length).toBeGreaterThan(1);
    expect(notice()).toHaveTextContent(/^Exported \d+ rows? to vigilia-/);
  });
});

describe("investigator actions", () => {
  const D = "Assignment & escalation desk";

  it("assigns one row to its suggested owner and turns its action into Review", async () => {
    const user = await open(/Investigators/);
    const before = within(region(D)).getAllByRole("button", { name: "Assign" }).length;
    await user.click(within(region(D)).getAllByRole("button", { name: "Assign" })[0]);
    expect(within(region(D)).queryAllByRole("button", { name: "Assign" })).toHaveLength(before - 1);
    expect(notice()).toHaveTextContent(/assigned to/);
  });

  it("auto-assigns every unowned item in view, then says there is nothing left", async () => {
    const user = await open(/Investigators/);
    await user.click(screen.getByRole("button", { name: "Auto-assign work" }));
    expect(within(region(D)).queryAllByRole("button", { name: "Assign" })).toHaveLength(0);
    expect(notice()).toHaveTextContent(/Assigned \d+ items to their suggested owners/);
    await user.click(screen.getByRole("button", { name: "Auto-assign work" }));
    expect(notice()).toHaveTextContent("Nothing to assign");
  });

  it("explains that availability is sample data", async () => {
    const user = await open(/Investigators/);
    await user.click(screen.getByRole("button", { name: "Manage availability" }));
    expect(notice()).toHaveTextContent("sample data");
  });
});

describe("create buttons", () => {
  it("creates a draft report at the top of the register and opens it", async () => {
    const user = await open(/Reports/);
    await user.click(screen.getByRole("button", { name: "Create report" }));
    await user.type(within(region("Regulatory report register")).getByLabelText("Report title"), "New SAR");
    await user.type(screen.getByLabelText("Alert IDs"), "ALT-000001");
    await user.click(screen.getByRole("button", { name: "Save draft" }));
    expect(await screen.findByRole("button", { name: "Open SAR-2026-0149" })).toBeInTheDocument();
    expect(notice()).toHaveTextContent("Draft SAR-2026-0149 created");
  });

  it("answers Schedule report", async () => {
    const user = await open(/Reports/);
    await user.click(screen.getByRole("button", { name: "Schedule report" }));
    expect(notice()).toHaveTextContent("Automated report scheduling is unavailable");
  });

  it("creates a shadow-testing rule", async () => {
    const user = await open(/Rules & models/);
    await user.click(screen.getByRole("button", { name: "Create rule" }));
    await user.type(screen.getByLabelText("Rule key"), "custom_rule");
    await user.type(screen.getByLabelText("Rule name"), "Custom rule");
    await user.click(screen.getByRole("button", { name: "Save new rule" }));
    expect(await screen.findByRole("heading", { name: /Selected rule · custom_rule/ })).toBeInTheDocument();
    expect(notice()).toHaveTextContent("Rule custom_rule created in testing");
  });
});

describe("notice", () => {
  it("can be dismissed", async () => {
    const user = await open(/Reports/);
    await user.click(screen.getByRole("button", { name: "Schedule report" }));
    await user.click(screen.getByRole("button", { name: "Dismiss notice" }));
    expect(notice()).toBeEmptyDOMElement();
  });
});
