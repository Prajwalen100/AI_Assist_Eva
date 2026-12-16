"use client";

/**
 * Session state for the whole app.
 *
 * The token lives in localStorage and the user record is re-fetched from
 * /auth/me on mount rather than trusted from storage: the server's view of a
 * role is authoritative, so a role revoked while a tab was open takes effect
 * on the next load instead of persisting in a stale cached object.
 */
import {
  createContext, useCallback, useContext, useEffect, useMemo, useState,
} from "react";
import { useRouter } from "next/navigation";

import { ApiError, api, setToken, setUnauthorizedHandler } from "./api";
import type { CurrentUser } from "./types";

interface AuthState {
  user: CurrentUser | null;
  college: { id: string; name: string; code: string } | null;
  permissions: Record<string, boolean> | null;
  loading: boolean;
  login: (email: string, password: string) => Promise<void>;
  logout: () => void;
}

const AuthContext = createContext<AuthState | null>(null);

/** Every account is a teacher and may do everything; the map is kept
    only so a future deployment can restrict without a schema change. */
const NO_PERMISSIONS: Record<string, boolean> = {};

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const router = useRouter();
  const [user, setUser] = useState<CurrentUser | null>(null);
  const [college, setCollege] = useState<AuthState["college"]>(null);
  const [permissions, setPermissions] = useState<Record<string, boolean> | null>(null);
  const [loading, setLoading] = useState(true);

  const logout = useCallback(() => {
    setToken(null);
    setUser(null);
    setCollege(null);
    setPermissions(null);
    router.push("/login");
  }, [router]);

  useEffect(() => {
    setUnauthorizedHandler(() => {
      setUser(null);
      setPermissions(null);
    });
    return () => setUnauthorizedHandler(null);
  }, []);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const me = await api.me();
        if (cancelled) return;
        setUser(me.user);
        setCollege(me.college);
        setPermissions(me.permissions);
      } catch {
        // No session, or it expired. Not an error worth surfacing: the
        // guarded layout redirects to /login.
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  const login = useCallback(async (email: string, password: string) => {
    const response = await api.login(email, password);
    setToken(response.access_token);
    setUser(response.user);
    setPermissions(response.permissions);
    try {
      const me = await api.me();
      setCollege(me.college);
    } catch (error) {
      if (!(error instanceof ApiError)) throw error;
    }
  }, []);

  const value = useMemo(
    () => ({ user, college, permissions, loading, login, logout }),
    [user, college, permissions, loading, login, logout],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthState {
  const context = useContext(AuthContext);
  if (!context) throw new Error("useAuth must be used inside AuthProvider");
  return context;
}

/** Permission flags, defaulting to "no" while the session is still loading. */
export function usePermissions(): Record<string, boolean> {
  return useAuth().permissions ?? NO_PERMISSIONS;
}
