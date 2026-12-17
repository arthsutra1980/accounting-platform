"use client";

import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import {
  ArrowRight,
  Ban,
  Building2,
  HardDrive,
  Landmark,
  ListChecks,
  ScrollText,
  ShieldCheck,
  UserX,
  Users,
} from "lucide-react";
import type { LucideIcon } from "lucide-react";

import { PageTitle } from "@/components/admin/parts";
import { Skeleton } from "@/components/ui/skeleton";
import { getOverview } from "@/lib/api/admin";
import { cn } from "@/lib/utils";

interface Tile {
  label: string;
  value: number;
  icon: LucideIcon;
  href?: string;
  /** red when non-zero */
  alert?: boolean;
}

const SHORTCUTS: { href: string; label: string; hint: string; icon: LucideIcon }[] = [
  {
    href: "/admin/jobs",
    label: "Jobs",
    hint: "Stuck or failed invoice reads, with re-queue",
    icon: ListChecks,
  },
  {
    href: "/admin/storage",
    label: "Storage",
    hint: "Usage per company and storage limits",
    icon: HardDrive,
  },
  {
    href: "/admin/audit",
    label: "Audit log",
    hint: "Every suspension, limit change and grant",
    icon: ScrollText,
  },
];

export function Overview() {
  const { data, isPending } = useQuery({
    queryKey: ["admin", "overview"],
    queryFn: getOverview,
  });

  const tiles: Tile[] = data
    ? [
        { label: "Organizations", value: data.orgs.total, icon: Building2, href: "/admin/orgs" },
        {
          label: "Suspended organizations",
          value: data.orgs.suspended,
          icon: Ban,
          href: "/admin/orgs",
          alert: true,
        },
        { label: "Companies", value: data.companies.total, icon: Landmark },
        { label: "Users", value: data.users.total, icon: Users, href: "/admin/users" },
        {
          label: "Suspended users",
          value: data.users.suspended,
          icon: UserX,
          href: "/admin/users",
          alert: true,
        },
        {
          label: "Platform admins",
          value: data.users.platform_admins,
          icon: ShieldCheck,
          href: "/admin/admins",
        },
      ]
    : [];

  return (
    <>
      <PageTitle
        title="Overview"
        description="Ledgerline across every organization: tenants, people and anything that needs your attention."
      />
      {isPending && <Skeleton className="h-28 w-full" />}
      <dl className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
        {tiles.map((t) => {
          const Icon = t.icon;
          const hot = t.alert && t.value > 0;
          const body = (
            <div className="flex items-start gap-3.5">
              <span
                className={cn(
                  "grid size-10 shrink-0 place-items-center rounded-lg",
                  hot ? "bg-danger-bg text-danger-fg" : "bg-brand-subtle text-brand-subtle-fg"
                )}
              >
                <Icon className="size-5" />
              </span>
              <div className="min-w-0 flex-1">
                <dt className="text-[12.5px] font-medium text-muted">{t.label}</dt>
                <dd
                  className={cn(
                    "mt-0.5 font-display text-[28px] font-semibold leading-none",
                    hot && "text-danger-fg"
                  )}
                >
                  {t.value}
                </dd>
              </div>
              {t.href && <ArrowRight aria-hidden className="size-4 self-center text-muted-2" />}
            </div>
          );
          const cls =
            "block rounded-[var(--radius)] border border-border bg-surface p-4 shadow-[var(--shadow-card)] transition-colors";
          return t.href ? (
            <Link
              key={t.label}
              href={t.href}
              className={cn(cls, "hover:border-brand/40 hover:bg-brand-subtle/30")}
            >
              {body}
            </Link>
          ) : (
            <div key={t.label} className={cls}>
              {body}
            </div>
          );
        })}
      </dl>

      {data && (
        <div className="space-y-2.5">
          <h2 className="text-[11px] font-semibold uppercase tracking-[0.09em] text-muted-2">
            Operations
          </h2>
          <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
            {SHORTCUTS.map(({ href, label, hint, icon: Icon }) => (
              <Link
                key={href}
                href={href}
                className="group flex items-center gap-3 rounded-[var(--radius)] border border-border bg-surface px-4 py-3.5 shadow-[var(--shadow-card)] transition-colors hover:border-brand/40 hover:bg-brand-subtle/30"
              >
                <Icon className="size-5 shrink-0 text-brand" />
                <span className="min-w-0 flex-1">
                  <span className="block text-[13.5px] font-semibold">{label}</span>
                  <span className="block truncate text-[12px] text-muted">{hint}</span>
                </span>
                <ArrowRight className="size-4 text-muted-2 transition-transform group-hover:translate-x-0.5" />
              </Link>
            ))}
          </div>
        </div>
      )}
    </>
  );
}
