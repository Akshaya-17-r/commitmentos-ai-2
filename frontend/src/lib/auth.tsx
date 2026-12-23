import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { get, post } from "./api";
import type { User } from "./types";

interface AuthState {
  user: User | null;
  loading: boolean;
  needsSetup: boolean;
  setUser: (u: User | null) => void;
  login: (identifier: string, password: string) => Promise<User | { needs_2fa: true }>;
  logout: () => Promise<void>;
  refresh: () => Promise<void>;
}

const Ctx = createContext<AuthState | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const qc = useQueryClient();
  const [user, setUser] = useState<User | null>(null);
  const [loading, setLoading] = useState(true);
  const [needsSetup, setNeedsSetup] = useState(false);

  const refresh = useCallback(async () => {
    try {
      setUser(await get<User>("/auth/me"));
    } catch {
      setUser(null);
      try { setNeedsSetup((await get<{ needs_setup: boolean }>("/auth/status")).needs_setup); } catch { /* backend down: login page shows it */ }
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { refresh(); }, [refresh]);
  useEffect(() => {
    const onOut = () => { setUser(null); qc.clear(); };
    window.addEventListener("cos:signed-out", onOut);
    return () => window.removeEventListener("cos:signed-out", onOut);
  }, [qc]);

  const login = async (identifier: string, password: string) => {
    const u = await post<User | { needs_2fa: true }>("/auth/login", { identifier, password });
    qc.clear();
    if (!("needs_2fa" in u)) setUser(u);
    return u;
  };
  const logout = async () => {
    try { await post("/auth/logout"); } finally { setUser(null); qc.clear(); }
  };

  return <Ctx.Provider value={{ user, loading, needsSetup, setUser: (u) => { setUser(u); if (u) setNeedsSetup(false); }, login, logout, refresh }}>{children}</Ctx.Provider>;
}

export function useAuth() {
  const v = useContext(Ctx);
  if (!v) throw new Error("useAuth outside AuthProvider");
  return v;
}
