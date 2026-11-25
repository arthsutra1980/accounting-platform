"use client";

import { usePathname } from "next/navigation";
import { Menu, Search } from "lucide-react";

import { Kbd } from "@/components/ui/button";
import { useAuth } from "@/lib/auth/auth-context";
import { useUI } from "@/lib/store/ui";

/** group · page breadcrumb for the supported routes. */
const CRUMBS: Record<string, [string, string]> = {
  "/invoices": ["Workspace", "Document inbox"],
  "/invoices/new": ["Workspace", "New entry"],
  "/users": ["Administration", "Users & access"],
};

function crumbFor(pathname: string): [string, string] {
  if (CRUMBS[pathname]) return CRUMBS[pathname];
  if (pathname.startsWith("/invoices/")) return ["Workspace", "Document"];
  return ["Workspace", ""];
}

/** Top bar: mobile menu, breadcrumb + active-company scope chip, search. */
export function Topbar() {
  const setPaletteOpen = useUI((s) => s.setPaletteOpen);
  const setSidebarOpen = useUI((s) => s.setSidebarOpen);
  const pathname = usePathname();
  const { activeCompany } = useAuth();
  const [group, page] = crumbFor(pathname);

  return (
    <header className="sticky top-0 z-20 flex min-h-[54px] shrink-0 flex-wrap items-center gap-3 border-b border-border bg-canvas/80 px-4 backdrop-blur-md sm:px-6">
      <button
        type="button"
        onClick={() => setSidebarOpen(true)}
        className="rounded-lg p-1.5 text-muted hover:bg-brand-tint md:hidden"
        aria-label="Open menu"
      >
        <Menu className="size-5" />
      </button>

      <nav className="flex min-w-0 items-center gap-1.5 text-[12.5px] text-muted">
        <span>{group}</span>
        {page && (
          <>
            <span className="text-muted-2">/</span>
            <span className="truncate font-semibold text-fg">{page}</span>
          </>
        )}
      </nav>

      {activeCompany && (
        <span className="rounded-full bg-brand-subtle px-2.5 py-0.5 text-[11px] font-semibold text-brand-subtle-fg">
          {activeCompany.name}
        </span>
      )}

      <button
        type="button"
        onClick={() => setPaletteOpen(true)}
        className="ml-auto flex h-9 w-full max-w-xs items-center gap-2 rounded-lg border border-border bg-surface px-3 text-sm text-muted-2 shadow-[var(--shadow-card)] hover:bg-surface-2"
        aria-label="Search or jump to"
      >
        <Search className="size-4" />
        <span className="hidden sm:inline">Search or jump to…</span>
        <span className="ml-auto flex items-center gap-1">
          <Kbd>Ctrl</Kbd>
          <Kbd>K</Kbd>
        </span>
      </button>
    </header>
  );
}
