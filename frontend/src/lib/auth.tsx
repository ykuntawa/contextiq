"use client";

import { createContext, useContext, useEffect, useState, type ReactNode } from "react";
import { useRouter } from "next/navigation";
import { api, setToken, type CurrentUser } from "./api";

interface AuthContextValue {
  user: CurrentUser | null;
  loading: boolean;
  login: (email: string, password: string) => Promise<void>;
  logout: () => void;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<CurrentUser | null>(null);
  // Computed synchronously during render (lazy initializer) rather than set
  // from inside the effect below, so the effect's only setState calls are
  // the ones inside the promise callbacks.
  const [loading, setLoading] = useState(
    () => typeof window !== "undefined" && !!window.localStorage.getItem("contextiq_token")
  );
  const router = useRouter();

  useEffect(() => {
    if (!loading) return;
    api
      .me()
      .then(setUser)
      .catch(() => setToken(null))
      .finally(() => setLoading(false));
  }, [loading]);

  async function login(email: string, password: string) {
    const response = await api.login(email, password);
    setToken(response.access_token);
    const currentUser = await api.me();
    setUser(currentUser);
    router.push("/workspace/instances");
  }

  function logout() {
    setToken(null);
    setUser(null);
    router.push("/login");
  }

  return (
    <AuthContext.Provider value={{ user, loading, login, logout }}>
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used within AuthProvider");
  return ctx;
}
