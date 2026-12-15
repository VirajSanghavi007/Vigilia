import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, expect, it, vi } from "vitest";
import App from "../../src/App";
import { installFakeGovernanceApi } from "../fakeGovernanceApi";

afterEach(() => vi.unstubAllGlobals());

it("loads, patches and reopens a persisted rule", async () => {
  const api = installFakeGovernanceApi();
  const user = userEvent.setup();
  render(<MemoryRouter initialEntries={["/rules"]}><App /></MemoryRouter>);
  expect(screen.getByText("Loading rules")).toBeInTheDocument();
  const selected = await screen.findByRole("region", { name: "Selected rule" });
  await user.selectOptions(within(selected).getByLabelText("Rule status"), "disabled");
  await user.clear(within(selected).getByLabelText("Description"));
  await user.type(within(selected).getByLabelText("Description"), "Paused for review");
  await user.click(within(selected).getByRole("button", { name: "Save rule" }));
  expect(await screen.findByText("Rule TM-014 saved")).toBeInTheDocument();
  expect(api.requests).toContainEqual({
    url: "/v1/rules/TM-014", method: "PATCH", body: { status: "disabled", description: "Paused for review" },
  });
  await user.click(within(selected).getByRole("link", { name: "View logic" }));
  const detail = await screen.findByRole("region", { name: "Detection logic" });
  expect(within(detail).getByLabelText("Rule status")).toHaveValue("disabled");
  expect(within(detail).getByLabelText("Description")).toHaveValue("Paused for review");
});

it("keeps the SAR form on evidence error, then saves the prefill and files the report", async () => {
  const api = installFakeGovernanceApi();
  const user = userEvent.setup();
  render(<MemoryRouter initialEntries={["/reports"]}><App /></MemoryRouter>);
  const register = screen.getByRole("region", { name: "Regulatory report register" });
  await user.click(within(register).getByRole("button", { name: "Create report" }));
  await user.type(within(register).getByLabelText("Report title"), "Two alerts");
  const ids = within(register).getByLabelText("Alert IDs");
  await user.type(ids, "ALT-000999");
  await user.click(within(register).getByRole("button", { name: "Save draft" }));
  expect(await within(register).findByRole("alert")).toHaveTextContent("existing alert IDs");
  await user.clear(ids);
  await user.type(ids, "ALT-000002, ALT-000001");
  await user.click(within(register).getByRole("button", { name: "Save draft" }));
  await screen.findByText("Draft SAR-2026-0149 created");
  const selected = screen.getByRole("region", { name: "Selected report" });
  expect(within(selected).getByLabelText("Narrative")).toHaveValue(
    "ALT-000002: Prefilled evidence\n\nALT-000001: Prefilled evidence",
  );
  await user.click(within(selected).getByRole("link", { name: "Open draft" }));
  const detail = await screen.findByRole("region", { name: "Filing" });
  await user.selectOptions(within(detail).getByLabelText("Report status"), "filed");
  await user.click(within(detail).getByRole("button", { name: "Save report" }));
  expect(await screen.findByText("Report SAR-2026-0149 saved")).toBeInTheDocument();
  expect(api.requests).toContainEqual({
    url: "/v1/reports/SAR-2026-0149", method: "PATCH",
    body: { status: "filed", title: "Two alerts", narrative: "ALT-000002: Prefilled evidence\n\nALT-000001: Prefilled evidence" },
  });
});

it.each([["rules", "Detection rule library"], ["reports", "Regulatory report register"]])(
  "shows a failed %s request without sample rows", async (resource, region) => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ detail: "Service unavailable" }), { status: 503 })));
    render(<MemoryRouter initialEntries={["/" + resource]}><App /></MemoryRouter>);
    const register = screen.getByRole("region", { name: region });
    expect(await within(register).findByRole("alert")).toHaveTextContent("Service unavailable");
    expect(within(register).getAllByRole("row")).toHaveLength(1);
    expect(within(register).getByRole("button", { name: "Export" })).toBeDisabled();
  },
);
