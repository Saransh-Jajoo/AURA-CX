"use client";

import React, { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react";

export type UserRole = "super_admin" | "tenant_admin" | "executive" | "manager" | "support_agent" | "qa_reviewer" | "read_only_analyst";

export interface User {
  id: string;
  email: string;
  name: string;
  role: UserRole;
  tenant_id: string | null;
  avatar: string;
  role_info?: {
    label: string;
    permissions: string[];
    description: string;
  };
}

interface AuthState {
  user: User | null;
  token: string | null;
  loading: boolean;
  login: (email: string, password: string) => Promise<void>;
  logout: () => void;
}

const API_BASE = typeof window !== "undefined"
  ? (window.location.hostname === "localhost" || window.location.hostname === "127.0.0.1" ? "http://localhost:8000" : "")
  : "http://backend:8000";
const AuthContext = createContext<AuthState | undefined>(undefined);

function readCookie(name: string): string | null {
  if (typeof document === "undefined") return null;
  const match = document.cookie.match(new RegExp(`(?:^|;\\s*)${name}=([^;]+)`));
  return match ? decodeURIComponent(match[1]) : null;
}

function csrfHeaders(): HeadersInit {
  const csrf = readCookie("aura_csrf");
  const h: Record<string, string> = { "Content-Type": "application/json" };
  if (csrf) h["X-CSRF-Token"] = csrf;
  return h;
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const readStoredAuth = () => {
    if (typeof window === "undefined") {
      return { user: null as User | null, token: null as string | null, loading: true };
    }
    const savedUser = sessionStorage.getItem("aura_user");
    const mirror = readCookie("aura_token");
    if (savedUser && mirror) {
      try {
        return { user: JSON.parse(savedUser) as User, token: mirror, loading: false };
      } catch {
        sessionStorage.removeItem("aura_user");
      }
    }
    return { user: null as User | null, token: null as string | null, loading: false };
  };
  const [auth, setAuth] = useState<{ user: User | null; token: string | null; loading: boolean }>({
    user: null,
    token: null,
    loading: true,
  });
  const { user, token, loading } = auth;

  useEffect(() => {
    const raf = requestAnimationFrame(() => setAuth(readStoredAuth()));
    const tryRefresh = async () => {
      if (typeof window === "undefined") return;
      if (!readCookie("aura_token") && readCookie("aura_refresh")) {
        try {
          const res = await fetch(`${API_BASE}/api/v1/auth/refresh`, {
            method: "POST",
            credentials: "include",
            headers: csrfHeaders(),
            body: "{}",
          });
          if (res.ok) {
            const data = await res.json();
            sessionStorage.setItem("aura_user", JSON.stringify(data.user));
            setAuth({ user: data.user, token: readCookie("aura_token"), loading: false });
          }
        } catch {
          // ignore network errors
        }
      }
    };
    tryRefresh();
    return () => cancelAnimationFrame(raf);
  }, []);

  const login = useCallback(async (email: string, password: string) => {
    const form = new URLSearchParams();
    form.append("username", email);
    form.append("password", password);

    const res = await fetch(`${API_BASE}/api/v1/auth/login`, {
      method: "POST",
      credentials: "include",
      headers: { "Content-Type": "application/x-www-form-urlencoded" },
      body: form.toString(),
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(err.detail || "Login failed");
    }

    const data = await res.json();
    sessionStorage.setItem("aura_user", JSON.stringify(data.user));
    setAuth({ user: data.user, token: readCookie("aura_token"), loading: false });
  }, []);

  const logout = useCallback(() => {
    fetch(`${API_BASE}/api/v1/auth/logout`, {
      method: "POST",
      credentials: "include",
      headers: csrfHeaders(),
      body: "{}",
    }).catch(() => undefined);
    setAuth({ user: null, token: null, loading: false });
    sessionStorage.removeItem("aura_user");
  }, []);

  return <AuthContext.Provider value={{ user, token, loading, login, logout }}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used within AuthProvider");
  return ctx;
}

export const ROLE_ROUTES: Record<UserRole, string[]> = {
  super_admin: [
    "/dashboard",
    "/dashboard/admin",
    "/dashboard/analytics",
    "/dashboard/profiles",
    "/dashboard/hitl",
    "/dashboard/shadow-tickets",
    "/dashboard/qa-review",
    "/dashboard/integrations",
    "/dashboard/subscriptions",
    "/dashboard/executive",
    "/dashboard/knowledge",
    "/dashboard/team",
    "/dashboard/settings",
    "/dashboard/voice",
    "/dashboard/compliance",
  ],
  tenant_admin: [
    "/dashboard",
    "/dashboard/admin",
    "/dashboard/analytics",
    "/dashboard/profiles",
    "/dashboard/hitl",
    "/dashboard/shadow-tickets",
    "/dashboard/qa-review",
    "/dashboard/integrations",
    "/dashboard/subscriptions",
    "/dashboard/executive",
    "/dashboard/knowledge",
    "/dashboard/team",
    "/dashboard/settings",
    "/dashboard/voice",
    "/dashboard/compliance",
  ],
  executive: ["/dashboard", "/dashboard/executive", "/dashboard/analytics", "/dashboard/subscriptions", "/dashboard/profiles", "/dashboard/integrations", "/dashboard/compliance", "/dashboard/settings"],
  manager: ["/dashboard", "/dashboard/analytics", "/dashboard/profiles", "/dashboard/hitl", "/dashboard/shadow-tickets", "/dashboard/qa-review", "/dashboard/knowledge", "/dashboard/team", "/dashboard/voice", "/dashboard/compliance"],
  qa_reviewer: ["/dashboard", "/dashboard/qa-review", "/dashboard/hitl", "/dashboard/analytics", "/dashboard/profiles", "/dashboard/knowledge", "/dashboard/voice"],
  support_agent: ["/dashboard", "/dashboard/profiles", "/dashboard/hitl", "/dashboard/knowledge", "/dashboard/voice"],
  read_only_analyst: ["/dashboard", "/dashboard/analytics", "/dashboard/profiles", "/dashboard/knowledge", "/dashboard/compliance"],
};

export const ROLE_DEFAULT_ROUTE: Record<UserRole, string> = {
  super_admin: "/dashboard/admin",
  tenant_admin: "/dashboard/admin",
  executive: "/dashboard/executive",
  manager: "/dashboard",
  qa_reviewer: "/dashboard/qa-review",
  support_agent: "/dashboard",
  read_only_analyst: "/dashboard/analytics",
};