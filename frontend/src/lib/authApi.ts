// Client for sign-in, sign-out and the signed-in user's profile
// (/v1/auth/*, /v1/me*). The session itself is an HttpOnly cookie the
// browser holds; this code never sees or stores the token.
import { request } from "./ledgerApi";

export type Me = {
  user_id: string;
  username: string;
  display_name: string;
  email: string | null;
  roles: string[];
  permissions: string[];
  session_id: string;
  created_at: string;
  last_login_at: string | null;
};

export type PermissionGrant = { permission: string; description: string; granted: boolean };
export type MyPermissions = { roles: string[]; permissions: PermissionGrant[] };

export type ActiveSession = {
  session_id: string;
  device: string;
  ip: string | null;
  started_at: string;
  last_active_at: string;
  expires_at: string;
  current: boolean;
};

export const login = (username: string, password: string) =>
  request<Me>("/auth/login", { method: "POST", body: { username, password } });
export const logout = () => request<void>("/auth/logout", { method: "POST" });
export const fetchMe = (signal?: AbortSignal) => request<Me>("/me", { signal });
export const fetchMyPermissions = (signal?: AbortSignal) => request<MyPermissions>("/me/permissions", { signal });
export const fetchMySessions = (signal?: AbortSignal) => request<ActiveSession[]>("/me/sessions", { signal });
export const revokeSession = (sessionId: string) =>
  request<void>(`/me/sessions/${encodeURIComponent(sessionId)}`, { method: "DELETE" });

/** "analyst" -> "Analyst"; several roles are joined in the order given. */
export const roleLabel = (roles: string[]) =>
  roles.length === 0 ? "No role" : roles.map((r) => r.charAt(0).toUpperCase() + r.slice(1)).join(", ");
