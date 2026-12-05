// The login session in sessionStorage: it survives a page reload but not closing the tab.
// Only the token, its expiry and the profile are kept; never the password.
import type { Me, TokenOut } from "../api/types";

export const SESSION_KEY = "lq.session";

export interface Session {
  token: string;
  expiresAt: string; // ISO time from the API
  user: Me;
}

export function fromToken(token: TokenOut): Session {
  return { token: token.access_token, expiresAt: token.expires_at, user: token.user };
}

/** True when the session has expired, or will within `marginMs` (default 30 seconds). */
export function isExpired(session: Session, now: number = Date.now(), marginMs = 30_000): boolean {
  const end = Date.parse(session.expiresAt);
  return Number.isNaN(end) || end - marginMs <= now;
}

/** Milliseconds until the session should end (0 if already over). */
export function msUntilExpiry(session: Session, now: number = Date.now(), marginMs = 30_000): number {
  const end = Date.parse(session.expiresAt);
  return Number.isNaN(end) ? 0 : Math.max(0, end - marginMs - now);
}

function storage(): Storage | null {
  try {
    return window.sessionStorage;
  } catch {
    return null; // storage blocked by the browser: the session lives in memory only
  }
}

export function saveSession(session: Session): void {
  try {
    storage()?.setItem(SESSION_KEY, JSON.stringify(session));
  } catch {
    // full or blocked storage: keep working for this page
  }
}

export function clearSession(): void {
  try {
    storage()?.removeItem(SESSION_KEY);
  } catch {
    // nothing to clear
  }
}

/** The saved session, or null if there is none, it is damaged or it has expired. */
export function loadSession(now: number = Date.now()): Session | null {
  let raw: string | null = null;
  try {
    raw = storage()?.getItem(SESSION_KEY) ?? null;
  } catch {
    return null;
  }
  if (!raw) return null;
  try {
    const value = JSON.parse(raw) as Partial<Session>;
    if (typeof value.token !== "string" || typeof value.expiresAt !== "string" || !value.user) {
      clearSession();
      return null;
    }
    const session = value as Session;
    if (isExpired(session, now)) {
      clearSession();
      return null;
    }
    return session;
  } catch {
    clearSession();
    return null;
  }
}
