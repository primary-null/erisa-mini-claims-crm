import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";
import { useQueryClient } from "@tanstack/react-query";
import { AutoPrimeSession } from "../components/AutoPrimeSession";
import { api, ApiError } from "../lib/api";
import { clearLastActivity, writeLastActivity } from "../lib/idleSession";
import type { User } from "../types/api";

interface AuthContextValue {
  user: User | null;
  isLoading: boolean;
  serverError: string | null;
  login: (email: string, password: string) => Promise<User>;
  register: (payload: {
    email: string;
    password: string;
    full_name: string;
  }) => Promise<User>;
  logout: () => Promise<void>;
  refreshSession: () => Promise<void>;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const queryClient = useQueryClient();
  const [user, setUser] = useState<User | null>(null);
  const [isLoading, setIsLoading] = useState(true);
  const [serverError, setServerError] = useState<string | null>(null);

  const refreshSession = useCallback(async () => {
    try {
      const current = await api.me();
      setUser(current);
      setServerError(null);
    } catch (err) {
      setUser(null);
      if (err instanceof ApiError && err.status === 0) {
        setServerError(err.detail);
      } else {
        setServerError(null);
      }
    } finally {
      setIsLoading(false);
    }
  }, []);

  useEffect(() => {
    void refreshSession();
  }, [refreshSession]);

  const login = useCallback(
    async (email: string, password: string) => {
      const signedIn = await api.login(email, password);
      writeLastActivity(Date.now());
      setUser(signedIn);
      setServerError(null);
      queryClient.clear();
      return signedIn;
    },
    [queryClient],
  );

  const register = useCallback(
    async (payload: { email: string; password: string; full_name: string }) => {
      const signedIn = await api.register(payload);
      writeLastActivity(Date.now());
      setUser(signedIn);
      setServerError(null);
      queryClient.clear();
      return signedIn;
    },
    [queryClient],
  );

  const logout = useCallback(async () => {
    try {
      await api.logout();
    } finally {
      clearLastActivity();
      setUser(null);
      queryClient.clear();
    }
  }, [queryClient]);

  const value = useMemo<AuthContextValue>(
    () => ({
      user,
      isLoading,
      serverError,
      login,
      register,
      logout,
      refreshSession,
    }),
    [user, isLoading, serverError, login, register, logout, refreshSession],
  );

  return (
    <AuthContext.Provider value={value}>
      {children}
      <AutoPrimeSession sessionKey={user?.id ?? null} />
    </AuthContext.Provider>
  );
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) {
    throw new Error("useAuth must be used inside AuthProvider");
  }
  return ctx;
}
