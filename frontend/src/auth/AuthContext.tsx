// Holds the login session for the whole app and connects it to the API client.
import { useQueryClient } from "@tanstack/react-query";
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import type { ReactNode } from "react";

import { configureClient } from "../api/client";
import * as endpoints from "../api/endpoints";
import type { Me, TokenOut } from "../api/types";
import { clearSession, fromToken, loadSession, msUntilExpiry, saveSession, type Session } from "./session";

export type EndReason = "expired" | "logged_out" | null;

export interface AuthValue {
  user: Me | null;
  /** Why the last session ended (shown on the login page). */
  endReason: EndReason;
  login: (email: string, password: string) => Promise<Me>;
  logout: () => Promise<void>;
  /** After a password change the API returns a new token (old ones stop working). */
  replaceToken: (token: TokenOut) => void;
}

const AuthContext = createContext<AuthValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const queryClient = useQueryClient();
  const [session, setSession] = useState<Session | null>(() => loadSession());
  const [endReason, setEndReason] = useState<EndReason>(null);
  const sessionRef = useRef(session);
  sessionRef.current = session;

  const end = useCallback(
    (reason: EndReason) => {
      clearSession();
      sessionRef.current = null;
      setSession(null);
      setEndReason(reason);
      queryClient.clear(); // nothing from the previous user stays on screen
    },
    [queryClient],
  );

  // Connect the API client before any screen loads data (child effects run before ours).
  useState(() => configureClient({ getToken: () => sessionRef.current?.token ?? null }));
  useEffect(() => {
    configureClient({
      getToken: () => sessionRef.current?.token ?? null,
      onUnauthorized: () => {
        if (sessionRef.current) end("expired");
      },
    });
  }, [end]);

  // A session restored after a reload is checked once with the API: the token may have been
  // revoked (logout elsewhere, password change) or the role changed since.
  const restored = useRef(session !== null);
  useEffect(() => {
    if (!restored.current) return;
    restored.current = false;
    const checkedToken = sessionRef.current?.token;
    endpoints
      .getMe()
      .then((user) => {
        const current = sessionRef.current;
        if (!current || current.token !== checkedToken) return; // logged out or in again meanwhile
        const next = { ...current, user };
        saveSession(next);
        sessionRef.current = next;
        setSession(next);
      })
      .catch(() => {
        // a 401 already ended the session (onUnauthorized); other errors: keep working
      });
  }, []);

  // End the session when the token runs out, even if the screen is idle.
  useEffect(() => {
    if (!session) return undefined;
    const timer = window.setTimeout(() => end("expired"), msUntilExpiry(session));
    return () => window.clearTimeout(timer);
  }, [session, end]);

  const start = useCallback((token: TokenOut) => {
    const next = fromToken(token);
    saveSession(next);
    sessionRef.current = next;
    setSession(next);
    setEndReason(null);
  }, []);

  const login = useCallback(
    async (email: string, password: string) => {
      const token = await endpoints.login(email, password);
      queryClient.clear();
      start(token);
      return token.user;
    },
    [queryClient, start],
  );

  const logout = useCallback(async () => {
    try {
      await endpoints.logout();
    } catch {
      // already logged out or API unreachable: end the local session anyway
    }
    end("logged_out");
  }, [end]);

  const value = useMemo<AuthValue>(
    () => ({ user: session?.user ?? null, endReason, login, logout, replaceToken: start }),
    [session, endReason, login, logout, start],
  );
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthValue {
  const value = useContext(AuthContext);
  if (!value) throw new Error("useAuth must be used inside <AuthProvider>");
  return value;
}
