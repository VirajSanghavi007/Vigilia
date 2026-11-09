// The sign-in page and the gate that decides whether the app shell or the
// sign-in page is shown. Accounts are created by an administrator with
// scripts/create_user.py: there is no self sign-up.
import { useEffect, useState, type FormEvent, type ReactNode } from "react";
import { LogIn, RefreshCw } from "lucide-react";
import { LedgerApiError } from "../lib/ledgerApi";
import { checkSession, signIn, useSession } from "../lib/session";
import { Logo } from "./Logo";
import { Note } from "./OpsParts";

export function SignInPage({ reason }: { reason?: string }) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<LedgerApiError | null>(null);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await signIn(username, password);
    } catch (err) {
      setError(err instanceof LedgerApiError ? err : new LedgerApiError(0, String(err)));
      setPassword("");
      setBusy(false);
    }
  };

  return (
    <main className="auth-screen">
      <form className="card auth-card" aria-label="Sign in" onSubmit={submit}>
        <Logo sub="Operations" />
        <h1>Sign in</h1>
        <p className="card-sub">Use the account your administrator created for you.</p>
        {reason && !error && <Note tone="warn">{reason}</Note>}
        {error && (
          <div role="alert">
            <Note tone="warn">{error.message}{error.hint && <> {error.hint}</>}</Note>
          </div>
        )}
        <label className="field">
          <span className="field-label">Username</span>
          <input aria-label="Username" autoComplete="username" autoFocus required maxLength={63}
            value={username} onChange={(e) => setUsername(e.target.value)} />
        </label>
        <label className="field">
          <span className="field-label">Password</span>
          <input aria-label="Password" type="password" autoComplete="current-password" required maxLength={1024}
            value={password} onChange={(e) => setPassword(e.target.value)} />
        </label>
        <button className="btn primary" type="submit" disabled={busy || !username || !password}>
          <LogIn size={13} />{busy ? "Signing in" : "Sign in"}
        </button>
        <p className="card-sub">Sessions end after 15 minutes without activity, and after 12 hours at most.</p>
      </form>
    </main>
  );
}

/** Shows `children` (the app shell) only to a signed-in user. */
export function SessionGate({ children }: { children: ReactNode }) {
  const session = useSession();
  useEffect(() => {
    if (session.status === "checking") void checkSession();
    // only on mount: later "checking" states come from checkSession itself
  }, []);

  switch (session.status) {
    case "signed-in":
      return <>{children}</>;
    case "signed-out":
      return <SignInPage reason={session.reason} />;
    case "error":
      return (
        <main className="auth-screen">
          <div className="card auth-card" role="alert" aria-label="Cannot check your session">
            <Logo sub="Operations" />
            <h1>Cannot reach Vigilia</h1>
            <Note tone="warn">{session.error.message}{session.error.hint && <> {session.error.hint}</>}</Note>
            <button className="btn primary" onClick={() => void checkSession()}><RefreshCw size={13} />Retry</button>
          </div>
        </main>
      );
    default:
      return <main className="auth-screen" aria-busy="true"><p className="card-sub">Checking your session</p></main>;
  }
}
