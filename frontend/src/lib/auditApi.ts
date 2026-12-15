// Client for the audit log (/v1/audit*). Read-only: events are written by
// the backend as side effects (sign-in, sign-out, revocations, denials).
import { queryString, request, type Page } from "./ledgerApi";

export const AUDIT_ACTIONS = [
  "auth.login", "auth.login_failed", "auth.logout", "auth.session_revoked", "auth.access_denied", "user.created",
  "auth.mfa_setup", "auth.mfa_confirm", "auth.mfa_challenge", "auth.mfa_verify", "auth.mfa_policy",
  "auth.oidc_start", "auth.oidc_callback", "auth.oidc_link",
] as const;
export const AUDIT_RESULTS = ["success", "failure", "denied"] as const;
export type AuditResult = (typeof AUDIT_RESULTS)[number];

export type AuditEvent = {
  event_id: string;
  occurred_at: string;
  actor_user_id: string | null;
  actor_username: string | null;
  action: string;
  result: AuditResult;
  target: string | null;
  ip: string | null;
  user_agent: string | null;
  session_id: string | null;
  details: Record<string, string | number | boolean | null>;
  prev_hash: string;
  row_hash: string;
};

export type RowCheck = { row_hash_valid: boolean; linked_to_previous: boolean; ok: boolean };
export type AuditEventDetail = { event: AuditEvent; previous_event_id: string | null; check: RowCheck };

export type ChainReport = {
  ok: boolean;
  checked: number;
  head_event_id: string | null;
  head_hash: string | null;
  first_bad_event_id: string | null;
  reason: string | null;
  verified_at: string;
};

export type AuditQuery = { action?: string[]; result?: AuditResult; actor?: string };

export const fetchAuditEvents = (q: AuditQuery, paging: { limit?: number; cursor?: string | null } = {}, signal?: AbortSignal) =>
  request<Page<AuditEvent>>(`/audit${queryString({
    action: q.action, result: q.result, actor: q.actor?.trim().toLowerCase(), limit: paging.limit, cursor: paging.cursor,
  })}`, { signal });
export const fetchAuditEvent = (id: string, signal?: AbortSignal) =>
  request<AuditEventDetail>(`/audit/${encodeURIComponent(id)}`, { signal });
export const verifyAuditChain = (signal?: AbortSignal) => request<ChainReport>("/audit/verify", { signal });

/** Audit event IDs are positive integers; anything else cannot exist. */
export const isAuditId = (id: string | undefined): id is string => !!id && /^[1-9]\d{0,18}$/.test(id);

const ACTION_LABELS: Record<string, string> = {
  "auth.login": "Signed in",
  "auth.login_failed": "Sign-in failed",
  "auth.logout": "Signed out",
  "auth.session_revoked": "Session revoked",
  "auth.access_denied": "Access denied",
  "user.created": "User created",
  "auth.mfa_setup": "Authenticator setup",
  "auth.mfa_confirm": "Authenticator confirmation",
  "auth.mfa_challenge": "Two-factor challenge",
  "auth.mfa_verify": "Two-factor verification",
  "auth.mfa_policy": "Role MFA policy",
  "auth.oidc_start": "SSO started",
  "auth.oidc_callback": "SSO callback",
  "auth.oidc_link": "SSO identity linked",
};
/** Readable label for an action code; unknown codes are shown as they are. */
export const actionLabel = (action: string) => ACTION_LABELS[action] ?? action;
export const actionCode = (label: string) => Object.entries(ACTION_LABELS).find(([, l]) => l === label)?.[0] ?? label;

const RESULT_LABELS: Record<AuditResult, string> = { success: "Success", failure: "Failed", denied: "Denied" };
export const resultLabel = (r: string) => RESULT_LABELS[r as AuditResult] ?? r;
export const resultCode = (label: string) =>
  (Object.entries(RESULT_LABELS).find(([, l]) => l === label)?.[0] as AuditResult | undefined);

/** A 64-char hex digest shortened for a table: first 12 and last 4. */
export const shortHash = (hex: string) => (hex.length > 20 ? `${hex.slice(0, 12)}…${hex.slice(-4)}` : hex);

/** Details as "key: value" lines in key order, null shown as "none". */
export const detailLines = (d: AuditEvent["details"]) =>
  Object.keys(d).sort().map((k) => `${k}: ${d[k] === null ? "none" : String(d[k])}`);
