"use client";

/**
 * Plan 0023 AC7: the platform admin area, outside the company shell. A non-admin
 * gets not-found; the server enforces every call anyway.
 *
 * Same chrome as the app (sidebar + top bar), so the admin area looks and
 * behaves like the rest of Ledgerline, with a dark "Platform admin" marker so
 * it's always clear this view spans every organization.
 */
import Link from "next/link";
import { notFound, usePathname, useRouter } from "next/navigation";
import { useEffect } from "react";
import {
  ArrowLeft,
  Building2,
  ChevronRight,
  HardDrive,
  LayoutDashboard,
  ListChecks,
  LogOut,
  Menu,
  ScrollText,
  ShieldCheck,
  Users,
} from "lucide-react";
import type { LucideIcon } from "lucide-react";

import { UserMenu } from "@/components/shell/user-menu";
import { useAuth } from "@/lib/auth/auth-context";
import { useUI } from "@/lib/store/ui";
import { cn } from "@/lib/utils";

interface NavLink {
  href: string;
  label: string;
  icon: LucideIcon;
}

const NAV_GROUPS: { label: string; items: NavLink[] }[] = [
  {
    label: "Platform",
    items: [{ href: "/admin", label: "Overview", icon: LayoutDashboard }],
  },
  {
    label: "Tenants",
    items: [
      { href: "/admin/orgs", label: "Organizations", icon: Building2 },
      { href: "/admin/users", label: "Users", icon: Users },
    ],
  },
  {
    label: "Operations",
    items: [
      { href: "/admin/jobs", label: "Jobs", icon: ListChecks },
      { href: "/admin/storage", label: "Storage", icon: HardDrive },
    ],
  },
  {
    label: "Governance",
    items: [
      { href: "/admin/audit", label: "Audit log", icon: ScrollText },
      { href: "/admin/admins", label: "Admins", icon: ShieldCheck },
    ],
  },
];

const isActive = (pathname: string, href: string) =>
  href === "/admin" ? pathname === href : pathname === href || pathname.startsWith(`${href}/`);

/** Breadcrumb for the top bar: section, then "Details" on a detail page. */
export function adminTrail(pathname: string): { label: string; href?: string }[] {
  for (const { items } of NAV_GROUPS)
    for (const item of items) {
      if (item.href === "/admin") continue;
      if (pathname === item.href) return [{ label: item.label }];
      if (pathname.startsWith(`${item.href}/`))
        return [{ label: item.label, href: item.href }, { label: "Details" }];
    }
  return [{ label: "Overview" }];
}

export function AdminShell({ children }: { children: React.ReactNode }) {
  const { user, isAuthenticated, isLoading, hasActiveOrg, logout } = useAuth();
  const router = useRouter();
  const pathname = usePathname();
  const sidebarOpen = useUI((s) => s.sidebarOpen);
  const close = () => useUI.getState().setSidebarOpen(false);

  useEffect(() => {
    if (!isLoading && !isAuthenticated) router.replace("/login");
  }, [isLoading, isAuthenticated, router]);

  // close the mobile drawer whenever the route changes
  useEffect(() => {
    useUI.getState().setSidebarOpen(false);
  }, [pathname]);

  if (isLoading || !isAuthenticated)
    return (
      <div className="grid min-h-dvh place-items-center text-sm text-muted">Loading…</div>
    );
  if (!user?.is_platform_admin) notFound();

  const initials = (user.name ?? user.email ?? "?")
    .split(" ")
    .map((p) => p[0])
    .slice(0, 2)
    .join("")
    .toUpperCase();
  const trail = adminTrail(pathname);

  return (
    <div className="flex h-dvh overflow-hidden">
      {sidebarOpen && (
        <div className="fixed inset-0 z-30 bg-black/30 md:hidden" onClick={close} aria-hidden />
      )}

      <aside
        style={{ backgroundImage: "linear-gradient(180deg,#fdfaf7,#fbf4ee)" }}
        className={cn(
          "fixed inset-y-0 left-0 z-40 flex h-full w-64 shrink-0 flex-col gap-0.5 overflow-y-auto border-r border-border px-2.5 py-3.5 transition-transform",
          "md:static md:translate-x-0",
          sidebarOpen ? "translate-x-0" : "-translate-x-full"
        )}
      >
        {/* brand */}
        <div className="flex items-center gap-2.5 px-2 pb-1">
          <span
            className="grid size-[30px] shrink-0 place-items-center rounded-lg font-display text-[15px] font-semibold text-white shadow-[var(--shadow-card)]"
            style={{ backgroundImage: "linear-gradient(135deg,#b85c38,#d68a5c)" }}
          >
            L
          </span>
          <span className="min-w-0">
            <span className="block truncate font-display text-[15px] font-semibold leading-tight">
              Ledgerline
            </span>
            <span className="block truncate text-[11px] text-muted">Platform admin</span>
          </span>
        </div>

        {/* scope: this view spans every tenant */}
        <div className="mx-1.5 mt-3 flex items-center gap-2 rounded-lg bg-fg px-3 py-2.5 text-surface shadow-[var(--shadow-card)]">
          <ShieldCheck className="size-4 shrink-0 opacity-90" />
          <span className="min-w-0">
            <span className="block text-[12.5px] font-semibold leading-tight">Admin console</span>
            <span className="block text-[11px] opacity-75">All organizations</span>
          </span>
        </div>

        <nav aria-label="Admin" className="mt-3 flex-1 space-y-0.5">
          {NAV_GROUPS.map((group) => (
            <div key={group.label}>
              <p className="px-2.5 pb-1 pt-3 text-[10.5px] font-semibold uppercase tracking-[0.09em] text-muted-2">
                {group.label}
              </p>
              {group.items.map(({ href, label, icon: Icon }) => {
                const active = isActive(pathname, href);
                return (
                  <Link
                    key={href}
                    href={href}
                    onClick={close}
                    aria-current={active ? "page" : undefined}
                    className={cn(
                      "flex items-center gap-2.5 rounded-md py-1.5 pl-2.5 pr-2.5 text-[13.5px] transition-colors",
                      active
                        ? "bg-brand-subtle font-semibold text-brand-subtle-fg"
                        : "text-fg hover:bg-brand-subtle/60"
                    )}
                  >
                    <Icon className="size-4 opacity-85" />
                    {label}
                  </Link>
                );
              })}
            </div>
          ))}
        </nav>

        {/* back to the books — or, with no org (AC2a), set one up */}
        <Link
          href={hasActiveOrg ? "/invoices" : "/onboarding"}
          className="mx-1.5 mt-3 flex items-center justify-center gap-2 rounded-lg border border-border bg-surface py-2 text-[13px] font-medium text-fg transition-colors hover:bg-surface-muted"
        >
          <ArrowLeft className="size-4" />
          {hasActiveOrg ? "Back to app" : "Set up an organization"}
        </Link>

        {/* account footer */}
        <div className="mt-3 flex items-center gap-2.5 border-t border-border px-1.5 pt-3">
          <span className="grid size-[30px] shrink-0 place-items-center rounded-full bg-dr-soft text-[12px] font-bold text-dr">
            {initials}
          </span>
          <span className="min-w-0 flex-1">
            <span className="block truncate text-[13px] font-medium">{user.name ?? "—"}</span>
            <span className="block truncate text-[11px] text-muted">Platform admin</span>
          </span>
          <button
            onClick={logout}
            title="Log out"
            aria-label="Log out"
            className="rounded-md p-1.5 text-muted hover:bg-danger-bg hover:text-danger-fg"
          >
            <LogOut className="size-4" />
          </button>
        </div>
      </aside>

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex h-14 shrink-0 items-center gap-3 border-b border-border bg-surface/80 px-4 backdrop-blur sm:px-6">
          <button
            type="button"
            className="rounded-md p-1.5 text-muted hover:bg-surface-muted md:hidden"
            aria-label="Open menu"
            onClick={() => useUI.getState().setSidebarOpen(true)}
          >
            <Menu className="size-5" />
          </button>
          <nav aria-label="Breadcrumb" className="flex min-w-0 items-center gap-1.5 text-[13px]">
            <Link href="/admin" className="text-muted hover:text-fg">
              Platform admin
            </Link>
            {trail.map((c) => (
              <span key={c.label} className="flex min-w-0 items-center gap-1.5">
                <ChevronRight className="size-3.5 shrink-0 text-muted-2" />
                {c.href ? (
                  <Link href={c.href} className="truncate text-muted hover:text-fg">
                    {c.label}
                  </Link>
                ) : (
                  <span className="truncate font-semibold text-fg">{c.label}</span>
                )}
              </span>
            ))}
          </nav>
          <span className="ml-auto hidden items-center gap-1.5 rounded-full bg-fg px-2.5 py-1 text-[11px] font-semibold text-surface sm:inline-flex">
            <ShieldCheck className="size-3.5" /> All organizations
          </span>
          <UserMenu />
        </header>
        <main className="relative flex-1 overflow-y-auto">
          <div className="mx-auto max-w-6xl space-y-5 px-4 py-6 sm:px-8 sm:py-8">{children}</div>
        </main>
      </div>
    </div>
  );
}
