import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import { api, clearToken, getToken, setToken } from "@/lib/api";

const AuthContext = createContext(null);

export function AuthProvider({ children }) {
  const [user, setUser] = useState(null);
  const [status, setStatus] = useState("loading"); // "loading" | "authenticated" | "guest"

  const refresh = useCallback(async () => {
    if (!getToken()) {
      setUser(null);
      setStatus("guest");
      return null;
    }
    try {
      const me = await api.me();
      setUser(me);
      setStatus("authenticated");
      return me;
    } catch {
      clearToken();
      setUser(null);
      setStatus("guest");
      return null;
    }
  }, []);

  useEffect(() => {
    refresh();
  }, [refresh]);

  const signIn = useCallback(async ({ email, password }) => {
    const res = await api.login({ email, password });
    setToken(res.token);
    setUser(res.user);
    setStatus("authenticated");
    return res.user;
  }, []);

  const signUp = useCallback(async ({ email, password, display_name }) => {
    const res = await api.register({ email, password, display_name });
    setToken(res.token);
    setUser(res.user);
    setStatus("authenticated");
    return res.user;
  }, []);

  const signOut = useCallback(async () => {
    // Best-effort server-side revocation (BUG-02). Even if the call fails
    // — e.g. network drop or already-revoked token — we still clear the
    // local session so the UI never wedges on logout.
    try {
      if (getToken()) {
        await api.logout();
      }
    } catch {
      /* ignore — the token gets cleared below regardless */
    }
    clearToken();
    setUser(null);
    setStatus("guest");
  }, []);

  const value = useMemo(
    () => ({ user, status, signIn, signUp, signOut, refresh }),
    [user, status, signIn, signUp, signOut, refresh]
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside <AuthProvider>");
  return ctx;
}
