import { render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { MemoryRouter } from "react-router-dom";
import App from "../../src/App";
import { installFakeAlertsApi, makeAlert } from "../fakeAlertsApi";

afterEach(() => vi.unstubAllGlobals());

const routes = [
  ["/alerts", "Investigation queue"], ["/alerts/ALT-000123", "Alert summary"],
  ["/cases", "Case management"], ["/cases/ALT-000123", "Case summary"],
  ["/investigators", "Assignment & escalation desk"],
];

it.each(routes)("opens %s with one live record", async (path, region) => {
  installFakeAlertsApi([makeAlert({ status: "escalated" })]);
  render(<MemoryRouter initialEntries={[path]}><App /></MemoryRouter>);
  await waitFor(() => {
    const content = screen.getByRole("region", { name: region });
    expect(within(content).getByText(/Acme Trading LLC/)).toBeInTheDocument();
  });
  expect(screen.queryByText("Demo data")).not.toBeInTheDocument();
});
