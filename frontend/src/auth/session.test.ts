import { describe, expect, it } from "vitest";

import { token } from "../test/fixtures";
import { clearSession, fromToken, isExpired, loadSession, msUntilExpiry, saveSession, SESSION_KEY } from "./session";

describe("session", () => {
  it("saves and loads a valid session", () => {
    const session = fromToken(token("manager"));
    saveSession(session);
    expect(loadSession()).toEqual(session);
    clearSession();
    expect(loadSession()).toBeNull();
  });

  it("drops an expired session", () => {
    saveSession(fromToken(token("admin", -1)));
    expect(loadSession()).toBeNull();
    expect(window.sessionStorage.getItem(SESSION_KEY)).toBeNull();
  });

  it("drops damaged data", () => {
    window.sessionStorage.setItem(SESSION_KEY, "{not json");
    expect(loadSession()).toBeNull();
    window.sessionStorage.setItem(SESSION_KEY, JSON.stringify({ token: 1 }));
    expect(loadSession()).toBeNull();
  });

  it("treats the last 30 seconds as expired", () => {
    const now = Date.parse("2026-11-21T10:00:00Z");
    const session = { token: "t", expiresAt: "2026-11-21T10:00:20Z", user: token().user };
    expect(isExpired(session, now)).toBe(true);
    expect(isExpired({ ...session, expiresAt: "2026-11-21T10:05:00Z" }, now)).toBe(false);
    expect(msUntilExpiry({ ...session, expiresAt: "2026-11-21T10:05:00Z" }, now)).toBe(270_000);
    expect(isExpired({ ...session, expiresAt: "garbage" }, now)).toBe(true);
  });
});
