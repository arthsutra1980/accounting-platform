"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import {
  BookOpen,
  BookText,
  CalendarDays,
  Contact,
  FilePlus2,
  Inbox,
  Landmark,
  ListTree,
  LogOut,
  Package,
  Scale,
  Settings,
  TrendingUp,
  Users,
  Zap,
} from "lucide-react";
import type { LucideIcon } from "lucide-react";

import { CompanySwitcher } from "@/components/shell/company-switcher";
import { OrgSwitcher } from "@/components/shell/org-switcher";
import { useAuth } from "@/lib/auth/auth-context";
import { useCan } from "@/lib/auth/use-can";
import { ROLE_LABELS } from "@/lib/api/auth-types";
import { inboxBadgeCount } from "@/lib/inbox";
import { useInboxDocuments } from "@/lib/inbox-queries";
import { useStockEnabled } from "@/lib/stock-queries";
import { useUI } from "@/lib/store/ui";
import { cn } from "@/lib/utils";

interface NavItem {
  href: string;
  label: string;
  icon: LucideIcon;
  adminOnly?: boolean;
  /** needs vouchers:write (hidden for the auditor) */
  writeOnly?: boolean;
  /** needs reports:read */
  reportsOnly?: boolean;
  /** shows the Document inbox count badge */
  inboxBadge?: boolean;
  /** only while the company has stock turned on (K1 `stock_enabled`) */
  stockOnly?: boolean;
}

interface NavGroup {
  label: string;
  items: NavItem[];
}

/**
 * Only backend-backed screens are rendered (ADR-0018 FE scope). Unsupported nav
 * (GST, Reconciliation, other Reports, Audit, Reference) stays HIDDEN
 * until its backend lands — no dead links.
 */
const NAV_GROUPS: NavGroup[] = [
  {
    label: "Workspace",
    items: [
      {
        href: "/invoices",
        label: "Document inbox",
        icon: Inbox,
        inboxBadge: true,
      },
    ],
  },
  {
    // every role holds vouchers:read + reports:read in the engine
    label: "Books",
    items: [
      // the mockup's report tabs: Ledger before Trial balance
      { href: "/books/ledger", label: "Ledger", icon: BookText },
      { href: "/books/trial-balance", label: "Trial balance", icon: Scale },
      {
        href: "/books/day-book",
        label: "Day book",
        icon: CalendarDays,
        reportsOnly: true,
      },
      {
        href: "/books/profit-and-loss",
        label: "Profit & Loss",
        icon: TrendingUp,
        reportsOnly: true,
      },
      {
        href: "/books/balance-sheet",
        label: "Balance sheet",
        icon: Landmark,
        reportsOnly: true,
      },
      { href: "/books/vouchers", label: "Vouchers", icon: BookOpen },
      {
        href: "/books/new-entry",
        label: "New entry",
        icon: FilePlus2,
        writeOnly: true,
      },
    ],
  },
  {
    // every role reads Masters (reports:read); edits are gated by masters:write
    label: "Masters",
    items: [
      {
        href: "/masters/chart-of-accounts",
        label: "Chart of accounts",
        icon: ListTree,
      },
      {
        href: "/masters/stock",
        label: "Stock items",
        icon: Package,
        stockOnly: true,
      },
      { href: "/masters/parties", label: "Parties", icon: Contact },
    ],
  },
  {
    label: "Administration",
    items: [
      { href: "/users", label: "Users & access", icon: Users, adminOnly: true },
      // every role holds company:read; edit controls are hidden by permission
      { href: "/settings", label: "Settings", icon: Settings },
    ],
  },
];

export function Sidebar() {
  const pathname = usePathname();
  const { user, activeOrg, activeCompany, isAdmin, logout } = useAuth();
  // the inbox's own query (same key): no extra request or polling of its own
  const { data: inboxDocs } = useInboxDocuments(activeCompany?.id ?? null);
  const badge = inboxBadgeCount(inboxDocs);
  const canWrite = useCan("vouchers:write");
  const canReport = useCan("reports:read");
  const stockOn = useStockEnabled() === true;
  const sidebarOpen = useUI((s) => s.sidebarOpen);
  const close = () => useUI.getState().setSidebarOpen(false);

  const initials = (user?.name ?? "?")
    .split(" ")
    .map((p) => p[0])
    .slice(0, 2)
    .join("")
    .toUpperCase();
  const roleLabel = activeOrg?.role ? ROLE_LABELS[activeOrg.role] : "Member";

  return (
    <>
      {sidebarOpen && (
        <div
          className="fixed inset-0 z-30 bg-black/30 md:hidden"
          onClick={close}
          aria-hidden
        />
      )}

      <aside
        style={{
          backgroundImage: "linear-gradient(180deg,#fdfaf7,#fbf4ee)",
        }}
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
            style={{
              backgroundImage: "linear-gradient(135deg,#b85c38,#d68a5c)",
            }}
          >
            L
          </span>
          <span className="min-w-0">
            <span className="block truncate font-display text-[15px] font-semibold leading-tight">
              Ledgerline
            </span>
            <span className="block truncate text-[11px] text-muted">
              {activeOrg?.name ?? "Accounting & GST"}
            </span>
          </span>
        </div>

        {/* ⚡ Quick voucher — the New entry builder in a modal (F8/F9/F6/F5) */}
        {canWrite && (
          <button
            type="button"
            onClick={() => {
              close();
              useUI.getState().openQuickVoucher();
            }}
            title="Quick voucher (F8 Sale · F9 Purchase · F6 Receipt · F5 Payment)"
            className="mx-1.5 mt-2 flex items-center justify-center gap-2 rounded-lg bg-brand py-2.5 text-[13px] font-semibold text-brand-fg shadow-[var(--shadow-card)] transition-colors hover:bg-brand-hover"
          >
            <Zap className="size-4" /> Quick voucher
          </button>
        )}

        {/* org + company context */}
        <div className="mt-3 space-y-2 px-1.5">
          <OrgSwitcher />
          <CompanySwitcher />
        </div>

        {/* nav */}
        <nav className="mt-3 flex-1 space-y-0.5">
          {NAV_GROUPS.map((group) => {
            const items = group.items.filter(
              (i) =>
                (!i.adminOnly || isAdmin) &&
                (!i.writeOnly || canWrite) &&
                (!i.reportsOnly || canReport) &&
                (!i.stockOnly || stockOn)
            );
            if (items.length === 0) return null;
            return (
              <div key={group.label}>
                <p className="px-2.5 pb-1 pt-3 text-[10.5px] font-semibold uppercase tracking-[0.09em] text-muted-2">
                  {group.label}
                </p>
                {items.map(({ href, label, icon: Icon, inboxBadge }) => {
                  const active =
                    pathname === href || pathname.startsWith(`${href}/`);
                  return (
                    <Link
                      key={href}
                      href={href}
                      onClick={close}
                      aria-current={active ? "true" : undefined}
                      className={cn(
                        "flex items-center gap-2.5 rounded-md px-2.5 py-1.5 text-[13.5px] transition-colors",
                        active
                          ? "bg-brand-subtle font-semibold text-brand-subtle-fg"
                          : "text-fg hover:bg-brand-subtle/60"
                      )}
                    >
                      <Icon className="size-4 opacity-85" />
                      {label}
                      {inboxBadge && badge > 0 && (
                        <span
                          className={cn(
                            "ml-auto min-w-[18px] rounded-full px-[7px] py-px text-center text-[10.5px] font-semibold text-white",
                            active ? "bg-brand-hover" : "bg-brand"
                          )}
                          aria-label={`${badge} document${badge === 1 ? "" : "s"} need attention`}
                        >
                          {badge}
                        </span>
                      )}
                    </Link>
                  );
                })}
              </div>
            );
          })}
        </nav>

        {/* account footer */}
        <div className="mt-3 flex items-center gap-2.5 border-t border-border px-1.5 pt-3">
          <span className="grid size-[30px] shrink-0 place-items-center rounded-full bg-dr-soft text-[12px] font-bold text-dr">
            {initials}
          </span>
          <span className="min-w-0 flex-1">
            <span className="block truncate text-[13px] font-medium">
              {user?.name ?? "—"}
            </span>
            <span className="block truncate text-[11px] text-muted">
              {roleLabel}
            </span>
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
    </>
  );
}
