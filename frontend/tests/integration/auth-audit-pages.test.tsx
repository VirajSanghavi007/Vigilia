// Sign-in, the Profile page and the Audit log against the fake API
// (tests/fakeLedgerApi.ts): real App, real routing, real session store and
// client, with fetch answered in memory.
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { MemoryRouter } from "react-router-dom";
import App from "../../src/App";
import { resetSession } from "../../src/lib/session";
import { paths } from "../../src/routes";
import { installFakeLedgerApi, TEST_ME, type FakeApi } from "../fakeLedgerApi";

afterEach(() => vi.unstubAllGlobals());

function open(path: string, setup?: (api: FakeApi) => void) {
  const api = installFakeLedgerApi();
  setup?.(api);
  render(<MemoryRouter initialEntries={[path]}><App /></MemoryRouter>);
  return { api, user: userEvent.setup() };
}
const region = (name: string) => screen.getByRole("region", { name });
const rows = (name: string) => within(region(name)).getAllByRole("row").slice(1);
const cells = (name: string, col: number) => rows(name).map((r) => within(r).getAllByRole("cell")[col].textContent);
const lastCall = (api: FakeApi, path: string) => api.calls.filter((u) => u.pathname === path).at(-1)!;

describe("sign-in gate", () => {
  const signedOut = (api: FakeApi) => api.reply("/v1/me", { status: 401, body: { detail: "Not signed in" } });

  it("asks a first-time visitor to sign in, with no warning", async () => {
    resetSession();
    open(paths.transactions, signedOut);
    expect(await screen.findByRole("form", { name: "Sign in" })).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(screen.queryByText(/session has ended/)).not.toBeInTheDocument();
    expect(screen.queryByRole("navigation")).not.toBeInTheDocument();
  });

  it("shows the server's reason when the cookie is no longer valid", async () => {
    resetSession();
    open(paths.transactions, (api) => api.reply("/v1/me", { status: 401, body: { detail: "Session expired" } }));
    await screen.findByRole("form", { name: "Sign in" });
    expect(screen.getByText("Session expired")).toBeInTheDocument();
  });

  it("reports a wrong password, clears it, and keeps the username", async () => {
    resetSession();
    const { api, user } = open(paths.transactions, signedOut);
    await user.type(await screen.findByLabelText("Username"), "amina");
    await user.type(screen.getByLabelText("Password"), "wrong");
    await user.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Wrong username or password");
    expect(screen.getByLabelText("Password")).toHaveValue("");
    expect(screen.getByLabelText("Username")).toHaveValue("amina");
    expect(api.requests).toContain("POST /v1/auth/login");
  });

  it("opens the app after a correct password and shows the real user in the sidebar", async () => {
    resetSession();
    const { api, user } = open(paths.transactions, signedOut);
    await user.type(await screen.findByLabelText("Username"), "amina");
    await user.type(screen.getByLabelText("Password"), "correct horse");
    await user.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByText("Amina Patel", { selector: ".user-name" })).toBeInTheDocument();
    expect(screen.getByText("Analyst", { selector: ".user-role" })).toBeInTheDocument();
    const sent = api.fetch.mock.calls.find(([u]) => u === "/v1/auth/login")![1] as RequestInit;
    expect(JSON.parse(sent.body as string)).toEqual({ username: "amina", password: "correct horse" });
  });

  it("disables Sign in until both fields are filled", async () => {
    resetSession();
    const { user } = open(paths.transactions, signedOut);
    const button = await screen.findByRole("button", { name: "Sign in" });
    expect(button).toBeDisabled();
    await user.type(screen.getByLabelText("Username"), "amina");
    expect(button).toBeDisabled();
    await user.type(screen.getByLabelText("Password"), "x");
    expect(button).toBeEnabled();
  });

  it("shows the SSO link only when configured and submits MFA without resending the password", async () => {
    resetSession();
    const { api, user } = open(paths.transactions, (a) => {
      signedOut(a);
      a.reply("/v1/auth/options", { body: { sso_enabled: true } });
      a.reply("/v1/auth/login", { body: { mfa_required: true } });
      a.reply("/v1/auth/mfa/verify", { status: 401, body: { detail: "Invalid or already used verification code" } });
    });
    expect(await screen.findByRole("link", { name: "Sign in with SSO" })).toHaveAttribute("href", "/v1/auth/oidc/start");
    await user.type(screen.getByLabelText("Username"), "amina");
    await user.type(screen.getByLabelText("Password"), "correct horse");
    await user.click(screen.getByRole("button", { name: "Sign in" }));
    await screen.findByRole("heading", { name: "Verify sign-in" });
    expect(screen.queryByLabelText("Password")).not.toBeInTheDocument();
    await user.type(screen.getByLabelText("Verification code"), "000000");
    await user.click(screen.getByRole("button", { name: "Verify" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Invalid or already used verification code");
    api.reply("/v1/auth/mfa/verify", { body: TEST_ME });
    await user.type(screen.getByLabelText("Verification code"), "123456");
    await user.click(screen.getByRole("button", { name: "Verify" }));
    expect(await screen.findByText("Amina Patel", { selector: ".user-name" })).toBeInTheDocument();
    const sent = api.fetch.mock.calls.filter(([path]) => path === "/v1/auth/mfa/verify").at(-1)![1] as RequestInit;
    expect(JSON.parse(sent.body as string)).toEqual({ code: "123456" });
  });

  it("opens verification after an SSO callback and returns to sign-in when it expires", async () => {
    resetSession();
    const { user } = open("/?sso=mfa", (a) => {
      signedOut(a);
      a.reply("/v1/auth/mfa/verify", { status: 410, body: { detail: "Verification expired. Sign in again." } });
    });
    await user.type(await screen.findByLabelText("Verification code"), "123456");
    await user.click(screen.getByRole("button", { name: "Verify" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Verification expired");
    expect(screen.getByLabelText("Password")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Sign in with SSO" })).not.toBeInTheDocument();
  });

  it("keeps the workspace behind an administrator-required enrolment", async () => {
    resetSession();
    open(paths.transactions, (a) => {
      a.reply("/v1/me", { body: { ...TEST_ME, mfa_enrollment_required: true } });
      a.reply("/v1/me/mfa", { body: { available: true, enrolled: false, required: true } });
    });
    expect(await screen.findByRole("heading", { name: "Set up two-factor authentication" })).toBeInTheDocument();
    expect(await screen.findByRole("form", { name: "Authenticator setup" })).toBeInTheDocument();
    expect(screen.queryByRole("navigation")).not.toBeInTheDocument();
  });

  it("says the API is down instead of showing the sign-in form, and Retry checks again", async () => {
    resetSession();
    const { api, user } = open(paths.transactions, (a) => a.reply("/v1/me", { status: 503, body: { detail: "Database unavailable" } }));
    expect(await screen.findByRole("heading", { name: "Cannot reach Vigilia" })).toBeInTheDocument();
    expect(screen.queryByRole("form", { name: "Sign in" })).not.toBeInTheDocument();
    api.reply("/v1/me", { status: 401, body: { detail: "Not signed in" } });
    await user.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByRole("form", { name: "Sign in" })).toBeInTheDocument();
  });

  it("signs out from the sidebar: ends the session server-side and returns to sign-in", async () => {
    const { api, user } = open(paths.transactions);
    await user.click(await screen.findByRole("button", { name: "Sign out" }));
    expect(await screen.findByRole("form", { name: "Sign in" })).toBeInTheDocument();
    expect(api.requests).toContain("POST /v1/auth/logout");
  });

  it("drops to sign-in with a reason when any request comes back 401 mid-session", async () => {
    open(paths.transactions, (api) => api.reply("/v1/transactions", { status: 401, body: { detail: "Not signed in" } }));
    expect(await screen.findByRole("form", { name: "Sign in" })).toBeInTheDocument();
    expect(screen.getByText("Your session has ended. Sign in again.")).toBeInTheDocument();
  });

  it("keeps the public landing page outside the gate", async () => {
    resetSession();
    open(paths.landing, (api) => api.reply("/v1/me", { status: 401, body: { detail: "Not signed in" } }));
    expect(screen.getByRole("heading", { level: 1, name: "See the connection. Build the case." })).toBeInTheDocument();
    expect(screen.queryByRole("form", { name: "Sign in" })).not.toBeInTheDocument();
  });
});

describe("profile page", () => {
  const sessionItems = () => within(screen.getByRole("list", { name: "Active sessions" })).getAllByRole("listitem");

  it("enrols an authenticator and removes recovery codes after acknowledgement", async () => {
    const secret = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ";
    const uri = `otpauth://totp/Vigilia:amina?secret=${secret}&issuer=Vigilia`;
    const { user } = open(paths.profile, (a) => {
      a.reply("/v1/me/mfa", { body: { available: true, enrolled: false, required: false } });
      a.reply("/v1/me/mfa/setup", { body: { secret, uri } });
      a.reply("/v1/me/mfa/confirm", { body: { recovery_codes: ["a6cf804b9c4249cdd0db60387d97985e"] } });
    });
    const panel = within(region("Two-factor authentication"));
    await user.type(await panel.findByLabelText("Current password"), "correct horse");
    await user.click(panel.getByRole("button", { name: "Set up authenticator" }));
    expect(await panel.findByLabelText("Setup key")).toHaveValue(secret);
    expect(panel.getByRole("link", { name: "Open authenticator" })).toHaveAttribute("href", uri);
    await user.type(panel.getByLabelText("Authenticator code"), "123456");
    await user.click(panel.getByRole("button", { name: "Confirm authenticator" }));
    expect(await panel.findByRole("list", { name: "Recovery codes" })).toBeInTheDocument();
    expect(panel.queryByLabelText("Setup key")).not.toBeInTheDocument();
    await user.click(panel.getByRole("button", { name: "I saved the codes" }));
    expect(panel.queryByRole("list", { name: "Recovery codes" })).not.toBeInTheDocument();
    expect(panel.getByText("Authenticator enabled")).toBeInTheDocument();
  });

  it("shows the signed-in account and which permissions it holds", async () => {
    open(paths.profile);
    const account = region("Account");
    expect(within(account).getByRole("heading", { name: /Amina Patel/ })).toBeInTheDocument();
    expect(within(account).getByText("Analyst · @amina")).toBeInTheDocument();
    expect(within(account).getByText("amina@example.com")).toBeInTheDocument();
    const perms = await screen.findByRole("list", { name: "Permissions" });
    const items = within(perms).getAllByRole("listitem");
    expect(items.map((li) => [li.textContent, li.className])).toEqual([
      ["Read the audit log", "granted"], ["Read transactions and customers", "granted"], ["Create and disable users", "denied"],
    ]);
    expect(within(region("Account record")).getByText("7")).toBeInTheDocument();
    expect(within(region("Account record")).getByText("Jan 2, 2026 · 09:00:00 UTC")).toBeInTheDocument();
    expect(screen.getByLabelText("Display name")).toBeDisabled();
    expect(screen.getByLabelText("Work email")).toHaveValue("amina@example.com");
  });

  it("lists sessions, marks the current one, and revokes another through the API", async () => {
    const { api, user } = open(paths.profile);
    await screen.findByText("Safari on iOS");
    expect(sessionItems()).toHaveLength(2);
    expect(screen.getByText("(2 devices)")).toBeInTheDocument();
    expect(sessionItems()[0]).toHaveTextContent("This session");
    expect(sessionItems()[1]).toHaveTextContent("IP not recorded");
    expect(within(sessionItems()[0]).queryByRole("button", { name: "Revoke" })).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Revoke" }));
    await waitFor(() => expect(sessionItems()).toHaveLength(1));
    expect(api.requests).toContain("DELETE /v1/me/sessions/s-phone");
    expect(api.requests).not.toContain("DELETE /v1/me/sessions/s-current");
    expect(screen.getByText("(1 device)")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Sign out other sessions" })).toBeDisabled();
  });

  it("signs out every other session at once", async () => {
    const { api, user } = open(paths.profile, (a) => a.sessions.push({ ...a.sessions[1], session_id: "s-tablet", device: "Firefox on Linux" }));
    await screen.findByText("Firefox on Linux");
    await user.click(screen.getByRole("button", { name: "Sign out other sessions" }));
    await waitFor(() => expect(sessionItems()).toHaveLength(1));
    expect(api.requests.filter((r) => r.startsWith("DELETE"))).toEqual(["DELETE /v1/me/sessions/s-phone", "DELETE /v1/me/sessions/s-tablet"]);
  });

  it("shows a failed revoke instead of hiding it", async () => {
    const { user } = open(paths.profile, (a) => a.reply("/v1/me/sessions/s-phone", { status: 503, body: { detail: "Database unavailable" } }));
    await screen.findByText("Safari on iOS");
    await user.click(screen.getByRole("button", { name: "Revoke" }));
    expect(await within(region("Security & sessions")).findByRole("alert")).toHaveTextContent("Database unavailable");
    expect(sessionItems()).toHaveLength(2);
  });

  it("keeps preference edits as the page's new baseline and says they are not stored", async () => {
    const { user } = open(paths.profile);
    const P = "Your preferences, your workspace";
    const digest = screen.getByRole("switch", { name: /daily operations digest/ });
    await user.click(digest);
    expect(within(region(P)).getByText("Unsaved changes")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Save profile" }));
    expect(within(region(P)).getByText("All changes saved")).toBeInTheDocument();
    expect(screen.getByText(/Preferences are not stored on the server yet/)).toBeInTheDocument();
  });
});

describe("audit log page", () => {
  const A = "Chronological review";
  const loaded = () => screen.findByText("#30");

  it("lists real events newest first, 25 to a page, with readable actions", async () => {
    const { user } = open(paths.audit);
    await loaded();
    expect(rows(A)).toHaveLength(25);
    expect(cells(A, 0)[0]).toBe("10:00:00Jan 30, 2026");
    expect(cells(A, 2)[0]).toBe("Access deniedauth.access_denied");
    expect(cells(A, 4)[0]).toBe("Denied");
    expect(cells(A, 1)[5]).toBe("AnonymousNot signed in"); // event 25: failed sign-in, no user
    expect(within(region(A)).getByText(/^Showing 1–25 events/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Next page" }));
    await screen.findByText("#5");
    expect(rows(A)).toHaveLength(5);
  });

  it("opens the evidence panel for the clicked event, linking to its page", async () => {
    const { user } = open(paths.audit);
    await loaded();
    expect(screen.queryByRole("region", { name: "Evidence panel" })).not.toBeInTheDocument();
    await user.click(rows(A)[0]);
    const panel = region("Evidence panel");
    expect(within(panel).getByText("needed: audit:read")).toBeInTheDocument();
    expect(within(panel).getByText(/refused before any data/)).toBeInTheDocument();
    expect(within(panel).getByTitle("0".repeat(62) + "1e")).toHaveTextContent("000000000000…001e");
    expect(within(panel).getByRole("link", { name: /Open event/ })).toHaveAttribute("href", "/audit/30");
  });

  it("sends the action, result and actor filters to the API", async () => {
    const { api, user } = open(paths.audit);
    await loaded();
    await user.selectOptions(screen.getByLabelText("Action"), "Sign-in failed");
    await waitFor(() => expect(lastCall(api, "/v1/audit").searchParams.getAll("action")).toEqual(["auth.login_failed"]));
    await waitFor(() => expect(cells(A, 2).every((t) => t?.startsWith("Sign-in failed"))).toBe(true));
    await user.selectOptions(screen.getByLabelText("Action"), "All");
    await user.selectOptions(screen.getByLabelText("Result"), "Denied");
    await waitFor(() => expect(lastCall(api, "/v1/audit").searchParams.get("result")).toBe("denied"));
    expect(lastCall(api, "/v1/audit").searchParams.has("action")).toBe(false);
    await user.type(screen.getByLabelText("Filter by actor"), " Ben {Enter}");
    await waitFor(() => expect(lastCall(api, "/v1/audit").searchParams.get("actor")).toBe("ben"));
    await waitFor(() => expect(cells(A, 1).every((t) => t?.startsWith("ben"))).toBe(true));
    await user.click(screen.getByRole("button", { name: "Clear filter" }));
    await waitFor(() => expect(lastCall(api, "/v1/audit").searchParams.has("actor")).toBe(false));
    expect(screen.getByLabelText("Filter by actor")).toHaveValue("");
  });

  it("Access review lists recent denials and filters the table to them", async () => {
    const { api, user } = open(paths.audit);
    const list = await screen.findByRole("list", { name: "Recent denials" });
    expect(within(list).getAllByRole("listitem")).toHaveLength(5);
    expect(api.calls.some((u) => u.searchParams.get("result") === "denied" && u.searchParams.get("limit") === "5")).toBe(true);
    await user.click(screen.getByRole("button", { name: /Review events/ }));
    expect(screen.getByLabelText("Result")).toHaveValue("Denied");
    await waitFor(() => expect(cells(A, 4).every((t) => t === "Denied")).toBe(true));
  });

  it("verifies the hash chain on request and reports a break", async () => {
    const { api, user } = open(paths.audit);
    const card = region("Hash chain");
    expect(within(card).getByText("Not checked in this view yet.")).toBeInTheDocument();
    expect(api.requests).not.toContain("GET /v1/audit/verify");
    await user.click(within(card).getByRole("button", { name: "Verify hash chain" }));
    expect(await within(card).findByText(/Chain intact · 30 events checked/)).toBeInTheDocument();
    api.reply("/v1/audit/verify", { body: { ok: false, checked: 12, head_event_id: "30", head_hash: "ab", first_bad_event_id: "12", reason: "row hash does not match its contents", verified_at: "2026-01-30T10:00:00Z" } });
    await user.click(within(card).getByRole("button", { name: "Verify hash chain" }));
    expect(await within(card).findByRole("alert")).toHaveTextContent("Chain broken at event 12: row hash does not match its contents");
  });

  it("explains a 403 instead of showing an empty table", async () => {
    open(paths.audit, (api) => api.reply("/v1/audit", { status: 403, body: { detail: "Missing permission: audit:read" } }));
    expect(await within(region(A)).findByRole("alert")).toHaveTextContent("Missing permission: audit:read");
    expect(within(region(A)).queryByText("No events match these filters")).not.toBeInTheDocument();
  });
});

describe("audit event page", () => {
  it("shows a real event with its hashes, check result and a link to the previous event", async () => {
    open("/audit/30");
    expect(await screen.findByRole("heading", { level: 1, name: /^Access denied/ })).toBeInTheDocument();
    const integrity = region("Integrity");
    expect(within(integrity).getByText("0".repeat(62) + "1e")).toBeInTheDocument();
    expect(within(integrity).getByText(/matches its hash and links/)).toBeInTheDocument();
    expect(within(integrity).getByRole("link", { name: /Previous event/ })).toHaveAttribute("href", "/audit/29");
    expect(within(region("Event")).getByText("needed: audit:read")).toBeInTheDocument();
  });

  it("has no previous-event link on the first event", async () => {
    open("/audit/1");
    await screen.findByRole("region", { name: "Integrity" });
    expect(screen.queryByRole("link", { name: /Previous event/ })).not.toBeInTheDocument();
    expect(screen.getByText("No further details recorded.")).toBeInTheDocument();
  });

  it("flags an event that fails its integrity check", async () => {
    open("/audit/2", (api) => api.reply("/v1/audit/2", { body: {
      event: { event_id: "2", occurred_at: "2026-01-02T10:00:00Z", actor_user_id: "1", actor_username: "ben", action: "auth.login",
        result: "success", target: null, ip: null, user_agent: null, session_id: null, details: {}, prev_hash: "00", row_hash: "ff" },
      previous_event_id: "1", check: { row_hash_valid: false, linked_to_previous: true, ok: false },
    } }));
    const integrity = await screen.findByRole("region", { name: "Integrity" });
    expect(within(integrity).getByRole("alert")).toHaveTextContent(/fails its integrity check/);
    expect(within(integrity).getByText("No")).toBeInTheDocument();
  });

  it("shows Not found for an event that does not exist", async () => {
    open("/audit/999");
    expect(await screen.findByRole("heading", { level: 1, name: /^Audit event not found/ })).toBeInTheDocument();
  });

  it("keeps demo EVT- events from the sample alerts and cases, labelled as demo", async () => {
    const { api } = open("/audit/EVT-20260928-095412-4821");
    expect(screen.getByText(/Demo record/)).toBeInTheDocument();
    expect(api.calls.some((u) => u.pathname.startsWith("/v1/audit"))).toBe(false);
  });
});
