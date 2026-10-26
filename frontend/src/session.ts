import type { CompanySummary } from "./api";

export type Account = { login: string; name: string; role: string; group_id: string; companies: CompanySummary[] };

export type Session = { token: string; user: Account };

export const SESSION_EXPIRED = "insights:session-expired";

const KEY = "insights.session";

export function loadSession(): Session | null {
  try {
    const value = JSON.parse(localStorage.getItem(KEY) ?? "null");
    return value && typeof value.token === "string" && value.user ? value : null;
  } catch {
    return null;
  }
}

export function saveSession(session: Session | null) {
  try {
    if (session) localStorage.setItem(KEY, JSON.stringify(session));
    else localStorage.removeItem(KEY);
  } catch {
    return;
  }
}
