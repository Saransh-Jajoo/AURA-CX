"use client";

import React, { useState, useEffect } from "react";
import { useRouter, usePathname } from "next/navigation";
import Link from "next/link";
import Image from "next/image";
import { motion, AnimatePresence } from "framer-motion";
import { useAuth, ROLE_ROUTES, type UserRole } from "@/lib/auth-context";
import { Sidebar } from "@/components/sidebar";
import { PipelineTracker } from "@/components/pipeline-tracker";
import { AlertBanner } from "@/components/alert-banner";
import { ThemeToggleCompact } from "@/components/theme-toggle";
import { fetchShadowTickets } from "@/lib/api";
import {
  Bell, LayoutDashboard, Ticket, BarChart3,
  Brain, Users, Settings, ClipboardCheck, Link2,
} from "lucide-react";

/* ── Custom hook: detect screen width breakpoints ──────── */
function useMediaQuery(query: string) {
  const [matches, setMatches] = useState(() =>
    typeof window !== "undefined" ? window.matchMedia(query).matches : false,
  );
  useEffect(() => {
    if (typeof window === "undefined") return;
    const mql = window.matchMedia(query);
    const handler = (e: MediaQueryListEvent) => setMatches(e.matches);
    mql.addEventListener("change", handler);
    return () => mql.removeEventListener("change", handler);
  }, [query]);
  return matches;
}

/* ── Top-level tab nav items matching mockup ─────────────── */
const NAV_TABS = [
  { href: "/dashboard", label: "Command", icon: LayoutDashboard },
  { href: "/dashboard/hitl", label: "Cases", icon: Ticket },
  { href: "/dashboard/qa-review", label: "Review", icon: ClipboardCheck },
  { href: "/dashboard/analytics", label: "Risk", icon: BarChart3 },
  { href: "/dashboard/shadow-tickets", label: "Training", icon: Brain },
  { href: "/dashboard/profiles", label: "Customers", icon: Users },
  { href: "/dashboard/integrations", label: "Channels", icon: Link2 },
];

export default function DashboardLayout({ children }: { children: React.ReactNode }) {
  const { user, loading } = useAuth();
  const router = useRouter();
  const pathname = usePathname();
  const [collapsed, setCollapsed] = useState(false);
  const [alertVisible, setAlertVisible] = useState(true);
  const [alertMessage, setAlertMessage] = useState("");
  const [pipelineStage, setPipelineStage] = useState(0);

  const isMobile = useMediaQuery("(max-width: 768px)");
  const isTablet = useMediaQuery("(min-width: 769px) and (max-width: 1024px)");
  const allowedRoutes = user ? ROLE_ROUTES[user.role as UserRole] || [] : [];
  const canOpenSettings = allowedRoutes.includes("/dashboard/settings");
  const topNavTabs = NAV_TABS.filter((tab) => allowedRoutes.includes(tab.href));

  // Auto-collapse sidebar on tablet
  useEffect(() => {
    if (!isTablet) return;
    const id = requestAnimationFrame(() => setCollapsed(true));
    return () => cancelAnimationFrame(id);
  }, [isTablet]);

  // Auth guard
  useEffect(() => {
    if (!loading && !user) {
      router.replace("/login");
    }
  }, [user, loading, router]);

  // RBAC guard
  useEffect(() => {
    if (user) {
      const allowed = ROLE_ROUTES[user.role as UserRole] || [];
      if (!allowed.includes(pathname)) {
        const fallback = allowed[0] || "/dashboard";
        router.replace(fallback);
      }
    }
  }, [user, pathname, router]);

  // Fetch shadow ticket alerts from real API
  useEffect(() => {
    let mounted = true;
    async function loadAlerts() {
      try {
        const data = await fetchShadowTickets();
        if (mounted && data.shadow_tickets?.length > 0) {
          const critical = data.shadow_tickets.find((s) => s.severity === "critical");
          if (critical) {
            setAlertMessage(
              `HDBSCAN Shadow Ticket Detected: ${critical.title} — Urgent Investigation Required.`
            );
            setAlertVisible(true);
          }
        }
      } catch {
        setAlertMessage("");
      }
    }
    loadAlerts();
    return () => { mounted = false; };
  }, []);

  // Cycle pipeline stage based on route context
  useEffect(() => {
    const nextStage = pathname.includes("hitl")
      ? 4
      : pathname.includes("shadow-tickets")
      ? 3
      : pathname.includes("analytics")
      ? 5
      : pathname.includes("profiles")
      ? 2
      : pathname.includes("qa-review")
      ? 4
      : 0;
    const raf = requestAnimationFrame(() => setPipelineStage(nextStage));
    return () => cancelAnimationFrame(raf);
  }, [pathname]);

  if (loading) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-[var(--bg-primary)]">
        <div className="flex flex-col items-center gap-3">
          <div className="w-8 h-8 border-2 border-[var(--accent-primary)] border-t-transparent rounded-full animate-spin" />
          <p className="text-xs text-[var(--text-muted)]">Loading workspace…</p>
        </div>
      </div>
    );
  }

  if (!user) return null;

  return (
    <div className="flex min-h-screen bg-[var(--bg-primary)]">
      {/* Desktop/Tablet Sidebar — hidden on mobile via CSS */}
      {!isMobile && (
        <Sidebar collapsed={collapsed} onToggle={() => setCollapsed(!collapsed)} />
      )}

      <div className="flex-1 flex flex-col overflow-x-hidden min-w-0">
        {/* ── HDBSCAN Alert Banner ─────────────────────── */}
        <AlertBanner
          message={alertMessage}
          visible={alertVisible && !!alertMessage}
          onDismiss={() => setAlertVisible(false)}
        />

        {/* ── Top Navigation Bar (Tabbed) ─────────────── */}
        <header className="sticky top-0 z-30 bg-[var(--bg-secondary)]/80 backdrop-blur-xl border-b border-[var(--border-subtle)] safe-area-top">
          <div className="flex items-center justify-between px-3 sm:px-4 md:px-6 h-12 sm:h-14">
            {/* Logo + Tab Nav */}
            <div className="flex items-center gap-2 sm:gap-4 md:gap-6 min-w-0 flex-1">
              <div className="flex items-center gap-2 shrink-0">
                <Image
                  src="/logo_w.png"
                  alt="AURA-CX"
                  width={24}
                  height={24}
                  className="logo-adaptive object-contain sm:w-7 sm:h-7"
                />
                <span className="font-display text-sm font-bold tracking-tight hidden md:inline">
                  AURA-CX
                </span>
              </div>

              {/* Tabs — scrollable on all sizes */}
              <nav className="flex items-center gap-0.5 overflow-x-auto no-scrollbar whitespace-nowrap scroll-smooth shrink min-w-0 py-0.5">
                {topNavTabs.map((tab) => {
                  const isActive = pathname === tab.href ||
                    (tab.href !== "/dashboard" && pathname.startsWith(tab.href));
                  const Icon = tab.icon;
                  return (
                    <Link key={tab.href} href={tab.href}>
                      <div className="relative flex items-center gap-1 sm:gap-1.5 px-2 sm:px-3 py-2 rounded-[var(--radius-sm)] transition-colors">
                        <Icon className={`w-3.5 h-3.5 shrink-0 ${isActive ? "text-[var(--accent-primary)]" : "text-[var(--text-muted)]"}`} />
                        <span className={`text-[11px] sm:text-[12px] font-medium ${isActive ? "text-[var(--accent-primary)]" : "text-[var(--text-secondary)] hover:text-[var(--text-primary)]"}`}>
                          {tab.label}
                        </span>
                        {isActive && (
                          <motion.div
                            layoutId="tab-active"
                            className="absolute bottom-0 left-2 right-2 h-[2px] bg-[var(--accent-primary)] rounded-full"
                            transition={{ type: "spring", stiffness: 400, damping: 28 }}
                          />
                        )}
                      </div>
                    </Link>
                  );
                })}
              </nav>
            </div>

            {/* Right section */}
            <div className="flex items-center gap-1 sm:gap-2 shrink-0">
              {isMobile && <ThemeToggleCompact />}
              {isMobile && canOpenSettings && (
                <Link
                  href="/dashboard/settings"
                  title="Settings"
                  className={`p-2 rounded-[var(--radius-sm)] transition-all ${
                    pathname === "/dashboard/settings"
                      ? "text-[var(--accent-primary)] bg-[var(--accent-primary)]/8"
                      : "text-[var(--text-muted)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-card-hover)]"
                  }`}
                >
                  <Settings className="w-4 h-4" />
                </Link>
              )}
              <button title="Notifications" className="relative p-2 rounded-[var(--radius-sm)] text-[var(--text-muted)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-card-hover)] transition-all">
                <Bell className="w-4 h-4" />
                <span className="absolute top-1.5 right-1.5 w-1.5 h-1.5 bg-[var(--accent-rose)] rounded-full" />
              </button>
            </div>
          </div>

          {/* ── Pipeline Tracker — hidden on mobile via CSS ── */}
          <div className="border-t border-[var(--border-subtle)] pipeline-tracker-wrapper">
            <PipelineTracker
              activeStage={pipelineStage}
              onStageClick={(i) => setPipelineStage(i)}
            />
          </div>
        </header>

        {/* ── Page Content with transitions ───────────── */}
        <main className="flex-1">
          <div className="max-w-[1600px] mx-auto p-3 sm:p-4 md:p-6">
            <AnimatePresence mode="wait">
              <motion.div
                key={pathname}
                initial={{ opacity: 0, y: 6 }}
                animate={{ opacity: 1, y: 0 }}
                exit={{ opacity: 0, y: -4 }}
                transition={{ duration: 0.25, ease: [0.25, 0.1, 0.25, 1] }}
              >
                {children}
              </motion.div>
            </AnimatePresence>
          </div>
        </main>
      </div>

      {/* ── Mobile Bottom Navigation Bar ─────────────── */}
      {isMobile && (
        <nav className="mobile-bottom-nav" role="navigation" aria-label="Mobile navigation">
          {topNavTabs.slice(0, 5).map((tab) => {
            const isActive = pathname === tab.href ||
              (tab.href !== "/dashboard" && pathname.startsWith(tab.href));
            const Icon = tab.icon;
            return (
              <Link key={tab.href} href={tab.href} className={`mobile-bottom-nav-item ${isActive ? "active" : ""}`}>
                <Icon className="w-5 h-5" />
                <span>{tab.label}</span>
              </Link>
            );
          })}
        </nav>
      )}
    </div>
  );
}
