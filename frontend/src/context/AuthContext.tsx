import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import type { ReactNode } from "react";
import { authApi } from "../api/authApi";
import type { AuthUser } from "../api/authApi";
import { AUTH_UNAUTHORIZED_EVENT, setCsrfToken } from "../api/client";

interface AuthContextValue {
  user: AuthUser | null;
  loading: boolean;
  login: (username: string, password: string) => Promise<void>;
  localLogin: (userId?: number) => Promise<void>;
  logout: () => Promise<void>;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<AuthUser | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let active = true;
    function invalidate() {
      setCsrfToken(null);
      setUser(null);
    }
    window.addEventListener(AUTH_UNAUTHORIZED_EVENT, invalidate);
    authApi.me().then((result) => {
      if (active) {
        setCsrfToken(result.csrf_token);
        setUser(result.user);
      }
    }).catch(() => {
      if (active) invalidate();
    }).finally(() => {
      if (active) setLoading(false);
    });
    return () => {
      active = false;
      window.removeEventListener(AUTH_UNAUTHORIZED_EVENT, invalidate);
    };
  }, []);

  const login = useCallback(async (username: string, password: string) => {
    const result = await authApi.login(username, password);
    setCsrfToken(result.csrf_token);
    setUser(result.user);
  }, []);
  const logout = useCallback(async () => {
    await authApi.logout();
    setCsrfToken(null);
    setUser(null);
  }, []);
  const localLogin = useCallback(async (userId?: number) => {
    const result = await authApi.localLogin(userId);
    setCsrfToken(result.csrf_token);
    setUser(result.user);
  }, []);
  const value = useMemo(() => ({ user, loading, login, localLogin, logout }), [user, loading, login, localLogin, logout]);
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  const context = useContext(AuthContext);
  if (!context) throw new Error("useAuth must be used within AuthProvider");
  return context;
}
