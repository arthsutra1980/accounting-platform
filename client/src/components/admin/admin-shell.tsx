"use client";

/**
 * Plan 0023 AC7: the platform admin area, outside the company shell. A non-admin
 * gets not-found; the server enforces every call anyway.
 */
import Link from "next/link";
import { notFound, usePathname, useRouter } from "next/navigation";
import { useEffect } from "react";

import { UserMenu } from "@/components/shell/user-menu";
import { useAuth } from "@/lib/auth/auth-context";
import { cn } from "@/lib/utils";

const NAV = [
  { href: "/admin", label: "Overview" },
  { href: "/admin/orgs", label: "Organizations" },
  { href: "/admin/users", label: "Users" },
  { href: "/admin/jobs", label: "Jobs" },
  { href: "/admin/storage", label: "Storage" },
  { href: "/admin/audit", label: "Audit" },
  { href: "/admin/admins", label: "Admins" },
];

export function AdminShell({ children }: { children: React.ReactNode }) {
  const { user, isAuthenticated, isLoading, hasActiveOrg } = useAuth();
  const router = useRouter();
  const pathname = usePathname();

  useEffect(() => {
    if (!isLoading && !isAuthenticated) router.replace("/login");
  }, [isLoading, isAuthenticated, router]);

  if (isLoading || !isAuthenticated)
    return (
      <div className="grid min-h-dvh place-items-center text-sm text-muted">Loading…</div>
    );
  if (!user?.is_platform_admin) notFound();

  const active = (href: string) =>
    href === "/admin" ? pathname === href : pathname.startsWith(href);

  return (
    <div className="min-h-dvh">
      <header className="bg-fg text-surface">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center gap-3 px-4 py-3 sm:px-8">
          <p className="font-display text-[16px] font-semibold">
            Platform admin — all organizations
          </p>
          {/* AC2a: an admin may have no org, so there is no app to go back to */}
          <Link
            href={hasActiveOrg ? "/invoices" : "/onboarding"}
            className="ml-auto text-[13px] underline underline-offset-4"
          >
            {hasActiveOrg ? "Back to app" : "Set up an organization"}
          </Link>
          <UserMenu />
        </div>
      </header>
      <nav aria-label="Admin" className="border-b border-border bg-surface">
        <div className="mx-auto flex max-w-6xl gap-1 overflow-x-auto px-4 sm:px-8">
          {NAV.map((n) => (
            <Link
              key={n.href}
              href={n.href}
              aria-current={active(n.href) ? "page" : undefined}
              className={cn(
                "border-b-2 px-3 py-2.5 text-[13.5px]",
                active(n.href)
                  ? "border-brand font-semibold text-fg"
                  : "border-transparent text-muted hover:text-fg"
              )}
            >
              {n.label}
            </Link>
          ))}
        </div>
      </nav>
      <main className="mx-auto max-w-6xl space-y-5 px-4 py-6 sm:px-8 sm:py-8">
        {children}
      </main>
    </div>
  );
}
