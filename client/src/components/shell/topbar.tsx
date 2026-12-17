"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { Menu, Search } from "lucide-react";

import { UserMenu } from "@/components/shell/user-menu";
import { Kbd } from "@/components/ui/button";
import { useAuth } from "@/lib/auth/auth-context";
import { useUI } from "@/lib/store/ui";

/** One breadcrumb segment; `href` present ⇒ it's a link (an ancestor). */
interface Crumb {
  label: string;
  href?: string;
}

/**
 * A navigable trail: a non-link group label, then crumbs where every ancestor
 * links and the current page is a plain label. Nested document routes append a
 * leaf under "Document inbox" rather than replacing it.
 */
export function trailFor(pathname: string): { group: string; crumbs: Crumb[] } {
  const inbox: Crumb = { label: "Document inbox", href: "/invoices" };
  if (pathname === "/invoices")
    return { group: "Workspace", crumbs: [{ label: "Document inbox" }] };
  if (pathname === "/invoices/new")
    return { group: "Workspace", crumbs: [inbox, { label: "New entry" }] };
  if (pathname.startsWith("/invoices/"))
    return { group: "Workspace", crumbs: [inbox, { label: "Document" }] };
  const vouchers: Crumb = { label: "Vouchers", href: "/books/vouchers" };
  if (pathname === "/masters/ledger")
    return { group: "Masters", crumbs: [{ label: "Ledger" }] };
  if (pathname === "/masters/account-groups")
    return { group: "Masters", crumbs: [{ label: "Account groups" }] };
  if (pathname === "/masters/stock-groups")
    return { group: "Masters", crumbs: [{ label: "Stock groups" }] };
  if (pathname === "/masters/chart-of-accounts")
    return { group: "Masters", crumbs: [{ label: "Chart of accounts" }] };
  if (pathname === "/masters/stock")
    return { group: "Masters", crumbs: [{ label: "Stock items" }] };
  if (pathname.startsWith("/masters/stock/"))
    return {
      group: "Masters",
      crumbs: [
        { label: "Stock items", href: "/masters/stock" },
        { label: "Movements" },
      ],
    };
  if (pathname === "/masters/parties")
    return { group: "Masters", crumbs: [{ label: "Parties" }] };
  if (pathname === "/books/trial-balance")
    return { group: "Books", crumbs: [{ label: "Trial balance" }] };
  if (pathname === "/books/day-book")
    return { group: "Books", crumbs: [{ label: "Day book" }] };
  if (pathname === "/books/profit-and-loss")
    return { group: "Books", crumbs: [{ label: "Profit & Loss" }] };
  if (pathname === "/books/balance-sheet")
    return { group: "Books", crumbs: [{ label: "Balance sheet" }] };
  if (pathname === "/books/vouchers")
    return { group: "Books", crumbs: [{ label: "Vouchers" }] };
  if (pathname === "/books/new-entry")
    return { group: "Books", crumbs: [{ label: "New entry" }] };
  if (pathname.startsWith("/books/vouchers/"))
    return { group: "Books", crumbs: [vouchers, { label: "Voucher" }] };
  if (pathname === "/users")
    return { group: "Administration", crumbs: [{ label: "Users & access" }] };
  if (pathname === "/settings")
    return { group: "Administration", crumbs: [{ label: "Settings" }] };
  return { group: "Workspace", crumbs: [] };
}

/** Top bar: mobile menu, breadcrumb + active-company scope chip, search. */
export function Topbar() {
  const setPaletteOpen = useUI((s) => s.setPaletteOpen);
  const setSidebarOpen = useUI((s) => s.setSidebarOpen);
  const pathname = usePathname();
  const { activeCompany } = useAuth();
  const { group, crumbs } = trailFor(pathname);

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

      <nav
        aria-label="Breadcrumb"
        className="flex min-w-0 items-center gap-1.5 text-[12.5px] text-muted"
      >
        <span>{group}</span>
        {crumbs.map((c, i) => {
          const isLast = i === crumbs.length - 1;
          return (
            <span key={c.href ?? c.label} className="flex min-w-0 items-center gap-1.5">
              <span className="text-muted-2">/</span>
              {c.href && !isLast ? (
                <Link
                  href={c.href}
                  className="truncate text-muted transition-colors hover:text-fg"
                >
                  {c.label}
                </Link>
              ) : (
                <span
                  className="truncate font-semibold text-fg"
                  aria-current={isLast ? "page" : undefined}
                >
                  {c.label}
                </span>
              )}
            </span>
          );
        })}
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

      <UserMenu />
    </header>
  );
}
