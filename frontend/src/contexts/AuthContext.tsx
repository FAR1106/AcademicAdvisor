import { useQueryClient } from "@tanstack/react-query";
import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { api, refreshSession, setSessionHandlers, tokenStore, type AuthResponse } from "@/services/api";
import type { Portal, Role, User } from "@/types";

interface AuthState {
  user: User | null;
  /** True until the first session check (refresh cookie) has finished. */
  loading: boolean;
  signIn: (email: string, password: string, portal: Portal) => Promise<User>;
  demoSignIn: (role: Portal) => Promise<User>;
  acceptSession: (auth: AuthResponse) => void;
  signOut: () => Promise<void>;
  refresh: () => Promise<void>;
}

const AuthContext = createContext<AuthState | null>(null);

// eslint-disable-next-line react-refresh/only-export-components
export function homeFor(role: Role): string {
  if (role === "super_admin") return "/platform";
  if (role === "college_admin") return "/admin";
  return "/app";
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [loading, setLoading] = useState(true);
  const queryClient = useQueryClient();

  const endLocalSession = useCallback(() => {
    tokenStore.clear();
    setUser(null);
    queryClient.clear();
  }, [queryClient]);

  useEffect(() => {
    setSessionHandlers({ ended: endLocalSession, refreshed: setUser });
    // A page load has no access token; the httpOnly refresh cookie restores the session if it is still valid.
    refreshSession().then((auth) => setUser(auth?.user ?? null)).finally(() => setLoading(false));
  }, [endLocalSession]);

  const acceptSession = useCallback((auth: AuthResponse) => {
    queryClient.clear();
    tokenStore.set(auth.access_token);
    setUser(auth.user);
  }, [queryClient]);

  const signIn = useCallback(async (email: string, password: string, portal: Portal) => {
    const auth = await api.login(email, password, portal);
    acceptSession(auth);
    return auth.user;
  }, [acceptSession]);

  const demoSignIn = useCallback(async (role: Portal) => {
    const auth = await api.demoLogin(role);
    acceptSession(auth);
    return auth.user;
  }, [acceptSession]);

  const signOut = useCallback(async () => {
    try {
      await api.logout();
    } catch {
      /* the local session ends either way */
    }
    endLocalSession();
  }, [endLocalSession]);

  const refresh = useCallback(async () => {
    setUser(await api.me());
  }, []);

  const value = useMemo(() => ({ user, loading, signIn, demoSignIn, acceptSession, signOut, refresh }),
    [user, loading, signIn, demoSignIn, acceptSession, signOut, refresh]);
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

// eslint-disable-next-line react-refresh/only-export-components
export function useAuth(): AuthState {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside AuthProvider");
  return ctx;
}
