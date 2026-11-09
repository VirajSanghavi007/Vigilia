// Unit tests for the auth and audit clients and the session store: fetch is
// stubbed, so these check the requests sent and how replies are handled.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  actionCode, actionLabel, detailLines, fetchAuditEvent, fetchAuditEvents, isAuditId, resultCode, resultLabel,
  shortHash, verifyAuditChain,
} from "../../src/lib/auditApi";
import { fetchMe, fetchMyPermissions, fetchMySessions, login, logout, revokeSession, roleLabel } from "../../src/lib/authApi";
import { LedgerApiError, UNAUTHORIZED_EVENT, request } from "../../src/lib/ledgerApi";
import { checkSession, getSession, resetSession, signIn, signOut, subscribeSession } from "../../src/lib/session";
import { TEST_ME } from "../fakeLedgerApi";

afterEach(() => vi.unstubAllGlobals());

type Call = { url: string; init?: RequestInit };
function stubFetch(impl: (url: string, init?: RequestInit) => Response | Promise<Response>) {
  const calls: Call[] = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => { calls.push({ url, init }); return impl(url, init); }));
  return calls;
}
const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });

describe("request", () => {
  it("sends a JSON body with its content type and the method", async () => {
    const calls = stubFetch(() => json({ ok: 1 }));
    await request("/x", { method: "POST", body: { a: 1 } });
    expect(calls[0].url).toBe("/v1/x");
    expect(calls[0].init).toEqual({ method: "POST", body: '{"a":1}', headers: { "content-type": "application/json" } });
  });
  it("sends a plain GET with no init at all", async () => {
    const calls = stubFetch(() => json({}));
    await request("/x");
    expect(calls[0].init).toBeUndefined();
  });
  it("returns undefined for a 204 without reading a body", async () => {
    stubFetch(() => new Response(null, { status: 204 }));
    await expect(request("/x", { method: "DELETE" })).resolves.toBeUndefined();
  });
  it("announces a 401 with the server's detail, and still throws", async () => {
    stubFetch(() => json({ detail: "Session expired" }, 401));
    const seen: string[] = [];
    const on = (e: Event) => seen.push((e as CustomEvent<string>).detail);
    window.addEventListener(UNAUTHORIZED_EVENT, on);
    try {
      await expect(request("/me")).rejects.toMatchObject({ status: 401, message: "Session expired" });
    } finally {
      window.removeEventListener(UNAUTHORIZED_EVENT, on);
    }
    expect(seen).toEqual(["Session expired"]);
  });
  it("does not announce other errors", async () => {
    stubFetch(() => json({ detail: "Missing permission" }, 403));
    const on = vi.fn();
    window.addEventListener(UNAUTHORIZED_EVENT, on);
    try {
      await expect(request("/audit")).rejects.toMatchObject({ status: 403 });
    } finally {
      window.removeEventListener(UNAUTHORIZED_EVENT, on);
    }
    expect(on).not.toHaveBeenCalled();
  });
});

describe("auth client", () => {
  it("posts credentials to /auth/login", async () => {
    const calls = stubFetch(() => json(TEST_ME));
    await expect(login("amina", "pw")).resolves.toEqual(TEST_ME);
    expect(calls[0]).toMatchObject({ url: "/v1/auth/login", init: { method: "POST", body: '{"username":"amina","password":"pw"}' } });
  });
  it("posts to /auth/logout with no body", async () => {
    const calls = stubFetch(() => new Response(null, { status: 204 }));
    await logout();
    expect(calls[0]).toEqual({ url: "/v1/auth/logout", init: { method: "POST" } });
  });
  it("reads /me, /me/permissions and /me/sessions", async () => {
    const calls = stubFetch(() => json([]));
    await fetchMe();
    await fetchMyPermissions();
    await fetchMySessions();
    expect(calls.map((c) => c.url)).toEqual(["/v1/me", "/v1/me/permissions", "/v1/me/sessions"]);
  });
  it("revokes by encoded session id with DELETE", async () => {
    const calls = stubFetch(() => new Response(null, { status: 204 }));
    await revokeSession("a/b c");
    expect(calls[0]).toEqual({ url: "/v1/me/sessions/a%2Fb%20c", init: { method: "DELETE" } });
  });
  it("labels roles", () => {
    expect(roleLabel([])).toBe("No role");
    expect(roleLabel(["analyst"])).toBe("Analyst");
    expect(roleLabel(["admin", "auditor"])).toBe("Admin, Auditor");
  });
});

describe("audit client", () => {
  it("maps the query, lower-cases and trims the actor, and repeats actions", async () => {
    const calls = stubFetch(() => json({ items: [], next_cursor: null }));
    await fetchAuditEvents({ action: ["auth.login", "auth.logout"], result: "denied", actor: "  Amina " }, { limit: 25, cursor: "c1" });
    expect(calls[0].url).toBe("/v1/audit?action=auth.login&action=auth.logout&result=denied&actor=amina&limit=25&cursor=c1");
  });
  it("leaves an empty query bare", async () => {
    const calls = stubFetch(() => json({ items: [], next_cursor: null }));
    await fetchAuditEvents({});
    expect(calls[0].url).toBe("/v1/audit");
  });
  it("reads one event by encoded id and the chain report", async () => {
    const calls = stubFetch(() => json({}));
    await fetchAuditEvent("12");
    await verifyAuditChain();
    expect(calls.map((c) => c.url)).toEqual(["/v1/audit/12", "/v1/audit/verify"]);
  });
  it("accepts only positive integer ids that fit a bigint", () => {
    for (const ok of ["1", "42", "9".repeat(19)]) expect(isAuditId(ok)).toBe(true);
    for (const bad of [undefined, "", "0", "01", "-1", "1.5", "EVT-1", "9".repeat(20), "1 "]) expect(isAuditId(bad)).toBe(false);
  });
  it("round-trips action and result labels, passing unknown codes through", () => {
    expect(actionLabel("auth.access_denied")).toBe("Access denied");
    expect(actionCode("Access denied")).toBe("auth.access_denied");
    expect(actionLabel("x.unknown")).toBe("x.unknown");
    expect(actionCode("x.unknown")).toBe("x.unknown");
    expect(resultLabel("failure")).toBe("Failed");
    expect(resultCode("Failed")).toBe("failure");
    expect(resultLabel("odd")).toBe("odd");
    expect(resultCode("All")).toBeUndefined();
  });
  it("shortens long hashes to 12 + 4 and leaves short ones", () => {
    const h = "a".repeat(12) + "b".repeat(48) + "cdef";
    expect(shortHash(h)).toBe(`${"a".repeat(12)}…cdef`);
    expect(shortHash("x".repeat(20))).toBe("x".repeat(20));
    expect(shortHash("x".repeat(21))).toBe(`${"x".repeat(12)}…xxxx`);
  });
  it("lists details in key order with null as none", () => {
    expect(detailLines({ z: 1, a: null, m: true })).toEqual(["a: none", "m: true", "z: 1"]);
    expect(detailLines({})).toEqual([]);
  });
});

describe("session store", () => {
  beforeEach(() => resetSession());

  it("signs in from a live cookie", async () => {
    stubFetch(() => json(TEST_ME));
    await checkSession();
    expect(getSession()).toEqual({ status: "signed-in", me: TEST_ME });
  });
  it("treats no cookie as a quiet sign-out and an expired one as a reason", async () => {
    stubFetch(() => json({ detail: "Not signed in" }, 401));
    await checkSession();
    expect(getSession()).toEqual({ status: "signed-out", reason: undefined });
    stubFetch(() => json({ detail: "Session expired" }, 401));
    await checkSession();
    expect(getSession()).toEqual({ status: "signed-out", reason: "Session expired" });
  });
  it("reports an outage as an error, not a sign-out", async () => {
    stubFetch(() => json({ detail: "Database unavailable" }, 503));
    await checkSession();
    const s = getSession();
    expect(s.status).toBe("error");
    expect(s.status === "error" && s.error.status).toBe(503);
  });
  it("wraps a non-API failure as status 0", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => { throw new TypeError("boom"); }));
    await checkSession();
    const s = getSession();
    expect(s.status === "error" && s.error).toBeInstanceOf(LedgerApiError);
    expect(s.status === "error" && s.error.status).toBe(0);
  });
  it("signs in and out, notifying subscribers each time", async () => {
    const seen: string[] = [];
    const off = subscribeSession(() => seen.push(getSession().status));
    stubFetch((url) => (url.endsWith("/login") ? json(TEST_ME) : new Response(null, { status: 204 })));
    await signIn("amina", "pw");
    await signOut();
    off();
    expect(seen).toEqual(["signed-in", "signed-out"]);
  });
  it("leaves the state alone when sign-in fails", async () => {
    stubFetch(() => json({ detail: "Wrong username or password" }, 401));
    await expect(signIn("amina", "bad")).rejects.toMatchObject({ status: 401 });
    expect(getSession()).toEqual({ status: "checking" });
  });
  it("signs out locally even when the server call fails", async () => {
    stubFetch(() => json(TEST_ME));
    await signIn("amina", "pw");
    stubFetch(() => json({ detail: "down" }, 503));
    await expect(signOut()).rejects.toMatchObject({ status: 503 });
    expect(getSession()).toEqual({ status: "signed-out" });
  });
  it("drops to sign-in on any 401 while signed in, with a friendly reason for a missing cookie", async () => {
    stubFetch(() => json(TEST_ME));
    await signIn("amina", "pw");
    stubFetch(() => json({ detail: "Not signed in" }, 401));
    await expect(fetchMe()).rejects.toBeInstanceOf(LedgerApiError);
    expect(getSession()).toEqual({ status: "signed-out", reason: "Your session has ended. Sign in again." });
    stubFetch(() => json(TEST_ME));
    await signIn("amina", "pw");
    stubFetch(() => json({ detail: "Session revoked" }, 401));
    await expect(fetchMe()).rejects.toBeInstanceOf(LedgerApiError);
    expect(getSession()).toEqual({ status: "signed-out", reason: "Session revoked" });
  });
  it("ignores a 401 when not signed in (the form reports it)", () => {
    window.dispatchEvent(new CustomEvent(UNAUTHORIZED_EVENT, { detail: "x" }));
    expect(getSession()).toEqual({ status: "checking" });
  });
});
