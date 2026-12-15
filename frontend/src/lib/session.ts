// Who is signed in, shared by the whole app. A tiny external store (read with
// useSession) rather than React context, so the API client can sign the user
// out from anywhere: any 401 dispatches UNAUTHORIZED_EVENT, and the store
// drops back to the sign-in page with the server's reason.
import { useSyncExternalStore } from "react";
import { fetchMe, login, logout, verifyMfa, type Me } from "./authApi";
import { LedgerApiError, UNAUTHORIZED_EVENT } from "./ledgerApi";

export type SessionState =
  | { status: "checking" }
  | { status: "signed-out"; reason?: string }
  | { status: "signed-in"; me: Me }
  | { status: "error"; error: LedgerApiError };

let state: SessionState = { status: "checking" };
const listeners = new Set<() => void>();

function set(next: SessionState) {
  state = next;
  listeners.forEach((l) => l());
}

export const getSession = () => state;
export function subscribeSession(l: () => void) {
  listeners.add(l);
  return () => { listeners.delete(l); };
}
export const useSession = () => useSyncExternalStore(subscribeSession, getSession);

const asError = (e: unknown) => (e instanceof LedgerApiError ? e : new LedgerApiError(0, e instanceof Error ? e.message : String(e)));

/** Asks the server whether the cookie (if any) is a live session. */
export async function checkSession(): Promise<void> {
  set({ status: "checking" });
  try {
    set({ status: "signed-in", me: await fetchMe() });
  } catch (e) {
    const err = asError(e);
    // No cookie at all is the normal first visit: no message for that.
    if (err.status === 401) set({ status: "signed-out", reason: err.message === "Not signed in" ? undefined : err.message });
    else set({ status: "error", error: err });
  }
}

/** Throws LedgerApiError on a wrong password (401) or an outage (503 / 0), for the form to show. */
export async function signIn(username: string, password: string): Promise<"signed-in" | "mfa"> {
  const result = await login(username, password);
  if ("mfa_required" in result) return "mfa";
  set({ status: "signed-in", me: result });
  return "signed-in";
}

export async function finishSignIn(code: string): Promise<void> {
  set({ status: "signed-in", me: await verifyMfa(code) });
}

/** Ends the session server-side; the page signs out even if that call fails. */
export async function signOut(): Promise<void> {
  try {
    await logout();
  } finally {
    set({ status: "signed-out" });
  }
}

/** Tests and storybook-style renders: start already signed in as `me`. */
export const primeSession = (me: Me) => set({ status: "signed-in", me });
/** Back to the unknown state the app starts in. */
export const resetSession = () => set({ status: "checking" });

if (typeof window !== "undefined") {
  window.addEventListener(UNAUTHORIZED_EVENT, (e) => {
    if (state.status !== "signed-in") return; // a failed sign-in is the form's to report
    const reason = (e as CustomEvent<string>).detail;
    set({ status: "signed-out", reason: reason === "Not signed in" ? "Your session has ended. Sign in again." : reason });
  });
}
