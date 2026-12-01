"use client";

import { usePathname, useRouter } from "next/navigation";
import { useEffect } from "react";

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
 * - authenticated but no org yet → /onboarding (F2.1)
 */
export default function AppLayout({ children }: { children: React.ReactNode }) {
  const { isAuthenticated, isLoading, hasActiveOrg } = useAuth();
  const router = useRouter();
  const pathname = usePathname();
  useGlobalShortcuts();

  useEffect(() => {
    if (isLoading) return;
    if (!isAuthenticated) router.replace("/login");
    else if (!hasActiveOrg) router.replace("/onboarding");
  }, [isLoading, isAuthenticated, hasActiveOrg, router]);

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
    <div className="flex h-dvh overflow-hidden">
      <Sidebar />
      <div className="flex min-w-0 flex-1 flex-col">
        <Topbar />
        <main className="relative flex-1 overflow-y-auto">
          <div className="mx-auto max-w-6xl px-4 py-6 sm:px-8 sm:py-8">
            {children}
          </div>
        </main>
      </div>
      <CommandPalette />
      <QuickVoucherModal />
    </div>
  );
}
