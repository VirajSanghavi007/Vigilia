// The signed-in user's own account: identity, roles and permissions, and
// active sessions come from the API (/v1/me*). Preferences (language, time
// zone, emails) have no backend yet, so they are kept on this page only and
// say so; the theme is per device.
import { useState } from "react";
import { Check, Lock, ShieldCheck } from "lucide-react";
import { useNotice } from "./Notice";
import { profile, type ProfileForm } from "../data/ops";
import { fetchMyPermissions, fetchMySessions, revokeSession, roleLabel, type ActiveSession, type Me } from "../lib/authApi";
import { initials } from "../lib/format";
import { LedgerApiError, utcParts } from "../lib/ledgerApi";
import { isDirty } from "../lib/ops";
import { useSession } from "../lib/session";
import { paths } from "../routes";
import { ApiErrorNote, NotYet } from "./LedgerParts";
import { MfaPanel } from "./MfaPanel";
import { Field, More, Note, SaveBar, Toggle } from "./OpsParts";
import { useApi } from "./useLedger";
import { useTheme } from "./useTheme";
import { THEME_PREFS, type ThemePref } from "../lib/theme";

const LANGUAGES = ["English (United Kingdom)", "English (United States)", "Français", "Deutsch"];
const THEME_LABELS: Record<ThemePref, string> = { light: "Light", dark: "Dark", system: "Match system" };
const TIME_ZONES = ["UTC · Coordinated Universal Time", "Europe/London · GMT/BST", "Asia/Singapore · SGT", "America/New_York · ET"];

type Prefs = Omit<ProfileForm, "displayName">;
const initialPrefs: Prefs = {
  language: profile.form.language, timeZone: profile.form.timeZone,
  caseEmails: profile.form.caseEmails, dailyDigest: profile.form.dailyDigest,
};

/** "2026-01-30T10:00:00Z" -> "Jan 30, 2026 · 10:00:00 UTC". */
export const whenUtc = (iso: string) => `${utcParts(iso).join(" · ")} UTC`;

export function ProfilePage() {
  const session = useSession();
  if (session.status !== "signed-in") return null; // the gate never renders the shell otherwise
  return <Profile me={session.me} />;
}

function Profile({ me }: { me: Me }) {
  const [saved, setSaved] = useState<Prefs>(initialPrefs);
  const [form, setForm] = useState<Prefs>(initialPrefs);
  const notify = useNotice();
  const [theme, setTheme] = useTheme();
  const set = <K extends keyof Prefs>(k: K, v: Prefs[K]) => setForm((f) => ({ ...f, [k]: v }));
  const dirty = isDirty(form, saved);

  return (
    <>
      <section className="card profile-hero" role="region" aria-label="Account">
        <span className="avatar large">{initials(me.display_name)}</span>
        <div>
          <h2>{me.display_name}<span className="pill teal">Active account</span></h2>
          <p className="card-sub">{roleLabel(me.roles)} · @{me.username}</p>
          <p className="card-sub">{me.email ?? "No email on file"}</p>
        </div>
      </section>

      <div className="profile-layout">
        <div className="profile-col">
          <Access />
          <section className="card" role="region" aria-label="Account record">
            <h2>Account record</h2>
            <dl className="kv">
              <div><dt>User ID</dt><dd>{me.user_id}</dd></div>
              <div><dt>Member since</dt><dd>{whenUtc(me.created_at)}</dd></div>
              <div><dt>Last access review</dt><dd><NotYet why="Access reviews are not recorded yet." /></dd></div>
            </dl>
          </section>
          <div className="card info-box">
            <strong>Need to update your role?</strong>
            <p className="card-sub">Roles are assigned by an administrator. There is no self-service access request yet.</p>
            <More to={paths.support}>Contact administrator</More>
          </div>
        </div>

        <div className="profile-col wide">
          <section className="card" role="region" aria-label="Personal details">
            <h2>Personal details</h2>
            <div className="form-grid">
              <Field label="Display name" value={me.display_name} locked />
              <Field label="Username" value={me.username} locked />
              <Field label="Work email" value={me.email ?? ""} locked />
            </div>
            <Note>Account details are set when an administrator creates the account.</Note>
          </section>
          <section className="card" role="region" aria-label="Personal preferences">
            <h2>Personal preferences</h2>
            <div className="form-grid">
              <Field label="Language" value={form.language} options={LANGUAGES} onChange={(v) => set("language", v)} />
              <Field label="Display time zone" value={form.timeZone} options={TIME_ZONES} onChange={(v) => set("timeZone", v)} />
              <Field label="Theme" value={THEME_LABELS[theme]} options={THEME_PREFS.map((p) => THEME_LABELS[p])}
                note="Applies straight away on this device; not part of the saved profile."
                onChange={(v) => setTheme(THEME_PREFS.find((p) => THEME_LABELS[p] === v) ?? "system")} />
            </div>
            <Toggle label="Email me about my assigned cases" sub="New assignments, escalations and approaching deadlines." checked={form.caseEmails} onChange={(v) => set("caseEmails", v)} />
            <Toggle label="Send me the daily operations digest" sub="18:00 UTC on weekdays." checked={form.dailyDigest} onChange={(v) => set("dailyDigest", v)} />
            <Note tone="warn">Preferences are not stored on the server yet: they last until this page is reloaded.</Note>
          </section>
          <Sessions me={me} />
          <section className="card" role="region" aria-label="Two-factor authentication">
            <h2>Two-factor authentication</h2>
            <MfaPanel />
          </section>
        </div>
      </div>
      <SaveBar dirty={dirty} title="Your preferences, your workspace" sub="Personal changes do not alter workspace policies." saveLabel="Save profile"
        onSave={() => { setSaved(form); notify("Profile preferences saved for this session"); }} onCancel={() => { setForm(saved); notify("Changes discarded"); }} />
    </>
  );
}

function Access() {
  const load = useApi("me/permissions", fetchMyPermissions);
  return (
    <section className="card" role="region" aria-label="Your role & access">
      <h2>Your role & access</h2>
      {load.status === "error" && <ApiErrorNote error={load.error} />}
      {load.status === "loading" && <p className="card-sub" aria-busy="true">Loading permissions</p>}
      {load.status === "ok" && (
        <>
          <dl className="kv">
            <div><dt>Role</dt><dd>{roleLabel(load.data.roles)}</dd></div>
            <div><dt>Business-unit scope</dt><dd><NotYet why="Access is not scoped by business unit yet." /></dd></div>
          </dl>
          <ul className="access" aria-label="Permissions">
            {load.data.permissions.map((p) => (
              <li key={p.permission} className={p.granted ? "granted" : "denied"} title={p.permission}>
                {p.granted ? <Check size={12} /> : <Lock size={12} />}{p.description}
              </li>
            ))}
          </ul>
        </>
      )}
    </section>
  );
}

function Sessions({ me }: { me: Me }) {
  const [version, setVersion] = useState(0);
  const [busy, setBusy] = useState(false);
  const [actionError, setActionError] = useState<LedgerApiError | null>(null);
  const load = useApi(`me/sessions|${version}`, fetchMySessions);
  const sessions: ActiveSession[] = load.status === "ok" ? load.data : [];
  const others = sessions.filter((s) => !s.current);

  const revoke = async (ids: string[]) => {
    setBusy(true);
    setActionError(null);
    try {
      for (const id of ids) await revokeSession(id);
    } catch (e) {
      setActionError(e instanceof LedgerApiError ? e : new LedgerApiError(0, String(e)));
    } finally {
      setBusy(false);
      setVersion((v) => v + 1);
    }
  };

  return (
    <section className="card" role="region" aria-label="Security & sessions">
      <div className="card-head"><h2>Security & sessions</h2><span className="pill teal"><ShieldCheck size={11} />Protected</span></div>
      <dl className="kv three">
        <div><dt>Multi-factor authentication</dt><dd><NotYet why="MFA is not built yet." /></dd></div>
        <div><dt>Last successful sign-in</dt><dd>{me.last_login_at ? whenUtc(me.last_login_at) : "Never"}</dd></div>
      </dl>
      {load.status === "error" && <ApiErrorNote error={load.error} />}
      {actionError && <ApiErrorNote error={actionError} />}
      <h3 className="sub-head">Active sessions {load.status === "ok" && <span className="card-sub">({sessions.length} {sessions.length === 1 ? "device" : "devices"})</span>}</h3>
      {load.status === "loading" ? <p className="card-sub" aria-busy="true">Loading sessions</p> : (
        <ul className="checklist" aria-label="Active sessions">
          {sessions.map((s) => (
            <li key={s.session_id}>
              <span><strong>{s.device}</strong><span className="card-sub">{s.ip ?? "IP not recorded"} · last active {whenUtc(s.last_active_at)}</span></span>
              {s.current
                ? <span className="pill teal">This session</span>
                : <button className="btn small" disabled={busy} onClick={() => void revoke([s.session_id])}>Revoke</button>}
            </li>
          ))}
        </ul>
      )}
      <div className="table-actions spaced">
        <More to={paths.audit}>View the audit log</More>
        <button className="btn small" disabled={busy || others.length === 0} onClick={() => void revoke(others.map((s) => s.session_id))}>Sign out other sessions</button>
      </div>
      <Note>Sessions end after 15 minutes without activity, and after 12 hours at most. Revoking a session signs that device out on its next request.</Note>
    </section>
  );
}
