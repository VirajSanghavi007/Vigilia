import { useState, type FormEvent } from "react";
import { confirmMfa, fetchMfaStatus, startMfa, type MfaSetup } from "../lib/authApi";
import { LedgerApiError } from "../lib/ledgerApi";
import { Note } from "./OpsParts";
import { useApi } from "./useLedger";

export function MfaPanel({ onContinue }: { onContinue?: () => Promise<void> }) {
  const status = useApi("me/mfa", fetchMfaStatus);
  const [password, setPassword] = useState("");
  const [code, setCode] = useState("");
  const [setup, setSetup] = useState<MfaSetup | null>(null);
  const [recovery, setRecovery] = useState<string[]>([]);
  const [saved, setSaved] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      if (setup) {
        setRecovery((await confirmMfa(code)).recovery_codes);
        setSetup(null);
      } else {
        setSetup(await startMfa(password));
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
      if (err instanceof LedgerApiError && (err.status === 410 || err.status === 409)) setSetup(null);
    } finally {
      setPassword("");
      setCode("");
      setBusy(false);
    }
  };

  if (status.status === "loading") return <p className="card-sub" role="status">Checking authenticator setup</p>;
  if (status.status === "error") return <Note tone="warn">{status.error.message}</Note>;
  if (recovery.length) {
    return <div className="auth-fields">
      <p>Save these recovery codes securely. Each works once and is shown only here.</p>
      <ul aria-label="Recovery codes" className="recovery-codes">
        {recovery.map((value) => <li key={value}><code>{value}</code></li>)}
      </ul>
      <button className="btn primary" type="button" onClick={() => {
        setRecovery([]);
        setSaved(true);
        void onContinue?.();
      }}>{onContinue ? "I saved the codes, continue" : "I saved the codes"}</button>
    </div>;
  }
  if (status.data.enrolled || saved) return <p className="card-sub">Authenticator enabled</p>;
  if (!status.data.available) return <p className="card-sub">Authenticator setup is unavailable.</p>;

  return <form className="auth-fields" aria-label="Authenticator setup" onSubmit={submit}>
    {status.data.required && <p className="card-sub">Your role requires an authenticator.</p>}
    {error && <div role="alert"><Note tone="warn">{error}</Note></div>}
    {setup ? <>
      <p className="card-sub">Open your authenticator app or enter this setup key manually.</p>
      <a className="btn" href={setup.uri}>Open authenticator</a>
      <label className="field"><span className="field-label">Setup key</span><input readOnly value={setup.secret} /></label>
      <label className="field"><span className="field-label">Authenticator code</span>
        <input value={code} inputMode="numeric" autoComplete="one-time-code" maxLength={6} required
          onChange={(event) => setCode(event.target.value)} />
      </label>
      <button className="btn primary" disabled={busy || !/^\d{6}$/.test(code)}>Confirm authenticator</button>
      <button className="btn" type="button" disabled={busy}
        onClick={() => { setSetup(null); setCode(""); setError(""); }}>Start again</button>
    </> : <>
      <label className="field"><span className="field-label">Current password</span>
        <input type="password" autoComplete="current-password" value={password} required maxLength={1024}
          onChange={(event) => setPassword(event.target.value)} />
      </label>
      <button className="btn primary" disabled={busy || !password}>Set up authenticator</button>
    </>}
  </form>;
}
