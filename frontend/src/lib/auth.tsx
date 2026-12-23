import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { ApiError, get, post } from "./api";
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
  const [unreachable, setUnreachable] = useState(false);

  const refresh = useCallback(async () => {
    try {
      setUser(await get<User>("/auth/me"));
      setUnreachable(false);
    } catch (e) {
      // No connection at all (phone offline): say so instead of showing the sign-in page.
      if (e instanceof ApiError && e.status === 0 && !navigator.onLine) { setUnreachable(true); return; }
      setUnreachable(false);
      setUser(null);
      try { setNeedsSetup((await get<{ needs_setup: boolean }>("/auth/status")).needs_setup); } catch { /* backend down: login page shows it */ }
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { refresh(); }, [refresh]);
  useEffect(() => {
    if (!unreachable) return;
    const again = () => refresh();
    window.addEventListener("online", again);
    return () => window.removeEventListener("online", again);
  }, [unreachable, refresh]);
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

  if (unreachable) return (
    <div className="flex h-full flex-col items-center justify-center gap-3 p-6 text-center">
      <img src="/favicon.svg" alt="" className="size-10" />
      <h1 className="text-lg font-semibold">You're offline</h1>
      <p className="max-w-xs text-sm text-muted">CommitmentOS needs a connection to your team's server. It opens by itself when you're back online.</p>
      <button onClick={() => { setLoading(true); refresh(); }} className="rounded-lg border px-4 py-2 text-sm hover:bg-surface-2">Try again</button>
    </div>
  );
  return <Ctx.Provider value={{ user, loading, needsSetup, setUser: (u) => { setUser(u); if (u) setNeedsSetup(false); }, login, logout, refresh }}>{children}</Ctx.Provider>;
}

export function useAuth() {
  const v = useContext(Ctx);
  if (!v) throw new Error("useAuth outside AuthProvider");
  return v;
}
