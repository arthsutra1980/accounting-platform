"use client";

import { usePathname, useRouter } from "next/navigation";
import { useEffect } from "react";

import { AddCompanyHost } from "@/components/company/add-company-host";
import { QuickVoucherModal } from "@/components/entry/quick-voucher";
import { CommandPalette } from "@/components/shell/command-palette";
import { Sidebar } from "@/components/shell/sidebar";
import { Topbar } from "@/components/shell/topbar";
import { useAuth } from "@/lib/auth/auth-context";
import { useUI } from "@/lib/store/ui";
import { useGlobalShortcuts } from "@/lib/use-shortcuts";

/**
 * Dashboard shell + auth guard (F1.3).
 * - unauthenticated → /login
 * - authenticated but no org yet → /onboarding (F2.1), or /admin for a
 *   platform admin (plan 0023 AC2a)
 */
export default function AppLayout({ children }: { children: React.ReactNode }) {
  const { user, isAuthenticated, isLoading, hasActiveOrg } = useAuth();
  const platformAdmin = !!user?.is_platform_admin;
  const router = useRouter();
  const pathname = usePathname();
  useGlobalShortcuts();

  useEffect(() => {
    if (isLoading) return;
    if (!isAuthenticated) router.replace("/login");
    else if (!hasActiveOrg)
      router.replace(platformAdmin ? "/admin" : "/onboarding");
  }, [isLoading, isAuthenticated, hasActiveOrg, platformAdmin, router]);

  // close the mobile drawer whenever the route changes
  useEffect(() => {
    useUI.getState().setSidebarOpen(false);
  }, [pathname]);

  if (isLoading || !isAuthenticated || !hasActiveOrg) {
    return (
      <div
        className="grid h-dvh place-items-center text-sm text-muted"
        suppressHydrationWarning
      >
        Loading…
      </div>
    );
  }

  return (
    // print: no chrome, and the page grows instead of scrolling inside <main>
    <div className="flex h-dvh overflow-hidden print:block print:h-auto print:overflow-visible">
      <div className="contents print:hidden">
        <Sidebar />
      </div>
      <div className="flex min-w-0 flex-1 flex-col">
        <div className="contents print:hidden">
          <Topbar />
        </div>
        <main className="relative flex-1 overflow-y-auto print:overflow-visible">
          <div className="mx-auto max-w-6xl px-4 py-6 sm:px-8 sm:py-8 print:max-w-none print:p-0">
            {children}
          </div>
        </main>
      </div>
      <CommandPalette />
      <QuickVoucherModal />
      <AddCompanyHost />
    </div>
  );
}
