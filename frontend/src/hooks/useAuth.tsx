import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { api, session } from "../services/api";
import type { User } from "../types";

interface AuthState {
  user: User | null;
  login: (email: string, password: string) => Promise<void>;
  logout: () => void;
  can: (role: "viewer" | "analyst" | "admin") => boolean;
}

const AuthContext = createContext<AuthState | null>(null);
const RANK = { viewer: 1, analyst: 2, admin: 3 } as const;

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(() => (session.token() ? session.user() : null));

  useEffect(() => {
    session.onUnauthorized(() => setUser(null));
  }, []);

  const login = useCallback(async (email: string, password: string) => {
    const res = await api.login(email, password);
    session.set(res.access_token, res.user);
    setUser(res.user);
  }, []);

  const logout = useCallback(() => {
    session.clear();
    setUser(null);
  }, []);

  const can = useCallback((role: keyof typeof RANK) => !!user && RANK[user.role] >= RANK[role], [user]);

  const value = useMemo(() => ({ user, login, logout, can }), [user, login, logout, can]);
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthState {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside AuthProvider");
  return ctx;
}
