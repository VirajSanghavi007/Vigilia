// The sign-in page and the gate that decides whether the app shell or the
// sign-in page is shown. Accounts are created by an administrator with
// scripts/create_user.py: there is no self sign-up.
import { useEffect, useState, type FormEvent, type ReactNode } from "react";
import { LogIn, RefreshCw } from "lucide-react";
import { useSearchParams } from "react-router-dom";
import { fetchAuthOptions } from "../lib/authApi";
import { LedgerApiError } from "../lib/ledgerApi";
import { checkSession, finishSignIn, signIn, signOut, useSession } from "../lib/session";
import { Logo } from "./Logo";
import { MfaPanel } from "./MfaPanel";
import { Note } from "./OpsParts";
import { useApi } from "./useLedger";

export function SignInPage({ reason }: { reason?: string }) {
  const [search, setSearch] = useSearchParams();
  const [sso] = useState(() => search.get("sso"));
  const [mfa, setMfa] = useState(sso === "mfa");
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [code, setCode] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<LedgerApiError | null>(null);
  const options = useApi("auth/options", fetchAuthOptions);
  const ssoError = sso === "failed" ? "Single sign-on could not be completed." :
    sso === "locked" ? "Too many failed sign-in attempts. Try again in 15 minutes." : undefined;

  useEffect(() => {
    if (!search.has("sso")) return;
    const clean = new URLSearchParams(search);
    clean.delete("sso");
    setSearch(clean, { replace: true });
  }, [search, setSearch]);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      if (mfa) await finishSignIn(code);
      else if (await signIn(username, password) === "mfa") setMfa(true);
    } catch (err) {
      const failure = err instanceof LedgerApiError ? err : new LedgerApiError(0, String(err));
      setError(failure);
      if (failure.status === 410) setMfa(false);
    } finally {
      setPassword("");
      setCode("");
      setBusy(false);
    }
  };

  return (
    <main className="auth-screen">
      <form className="card auth-card" aria-label={mfa ? "Verify sign-in" : "Sign in"} onSubmit={submit}>
        <Logo sub="Operations" />
        <h1>{mfa ? "Verify sign-in" : "Sign in"}</h1>
        <p className="card-sub">{mfa ? "Enter a six-digit authenticator code or a recovery code." :
          "Use the account your administrator created for you."}</p>
        {!mfa && (ssoError || reason) && !error && <Note tone="warn">{ssoError || reason}</Note>}
        {error && (
          <div role="alert">
            <Note tone="warn">{error.message}{error.hint && <> {error.hint}</>}</Note>
          </div>
        )}
        {mfa ? (
          <label className="field" key="mfa">
            <span className="field-label">Verification code</span>
            <input autoComplete="one-time-code" autoFocus required maxLength={128}
              value={code} onChange={(e) => setCode(e.target.value)} />
          </label>
        ) : (
          <>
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
          </>
        )}
        <button className="btn primary" type="submit" disabled={busy || (mfa ? !code.trim() : !username || !password)}>
          <LogIn size={13} />{mfa ? "Verify" : busy ? "Signing in" : "Sign in"}
        </button>
        {mfa ? (
          <button className="btn" type="button" disabled={busy}
            onClick={() => { setMfa(false); setCode(""); setError(null); }}>Back to sign in</button>
        ) : options.status === "ok" && options.data.sso_enabled && (
          <a className="btn" href="/v1/auth/oidc/start">Sign in with SSO</a>
        )}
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
      if (session.me.mfa_enrollment_required) {
        return <main className="auth-screen"><div className="card auth-card">
          <Logo sub="Operations" />
          <h1>Set up two-factor authentication</h1>
          <MfaPanel onContinue={checkSession} />
          <button className="btn" type="button" onClick={() => void signOut()}>Sign out</button>
        </div></main>;
      }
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
