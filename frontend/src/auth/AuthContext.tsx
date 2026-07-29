import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react";

import { loginUser, registerUser } from "../api/auth";
import * as session from "../api/session";
import type { SessionUser } from "../api/types";

interface AuthContextValue {
  user: SessionUser | null;
  isAuthenticated: boolean;
  isBootstrapping: boolean;
  accessTokenExpiresAt: number | null;
  login: (email: string, password: string) => Promise<void>;
  register: (name: string, email: string, password: string) => Promise<void>;
  logout: () => void;
  forceExpireAccessToken: () => void;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<SessionUser | null>(session.getUser());
  const [accessTokenExpiresAt, setAccessTokenExpiresAt] = useState<number | null>(session.getAccessTokenExpiresAt());
  const [isBootstrapping, setIsBootstrapping] = useState(true);

  useEffect(() => {
    const unsubscribe = session.subscribe(() => {
      setUser(session.getUser());
      setAccessTokenExpiresAt(session.getAccessTokenExpiresAt());
    });
    session.onAuthFailure(() => {
      setUser(null);
      setAccessTokenExpiresAt(null);
    });
    void session.bootstrapSession().finally(() => setIsBootstrapping(false));
    return unsubscribe;
  }, []);

  const login = useCallback(async (email: string, password: string) => {
    await loginUser(email, password);
  }, []);

  const register = useCallback(async (name: string, email: string, password: string) => {
    await registerUser(name, email, password);
  }, []);

  const logout = useCallback(() => session.clearSession(), []);

  const value: AuthContextValue = {
    user,
    isAuthenticated: user !== null,
    isBootstrapping,
    accessTokenExpiresAt,
    login,
    register,
    logout,
    forceExpireAccessToken: session.forceExpireAccessToken,
  };

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used within an AuthProvider");
  return ctx;
}
