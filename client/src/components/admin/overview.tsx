"use client";

import Link from "next/link";
import { useQuery } from "@tanstack/react-query";

import { PageTitle } from "@/components/admin/parts";
import { Skeleton } from "@/components/ui/skeleton";
import { getOverview } from "@/lib/api/admin";

export function Overview() {
  const { data, isPending } = useQuery({
    queryKey: ["admin", "overview"],
    queryFn: getOverview,
  });

  const tiles = data
    ? [
        { label: "Organizations", value: data.orgs.total, href: "/admin/orgs" },
        { label: "Suspended organizations", value: data.orgs.suspended, href: "/admin/orgs" },
        { label: "Companies", value: data.companies.total },
        { label: "Users", value: data.users.total, href: "/admin/users" },
        { label: "Suspended users", value: data.users.suspended, href: "/admin/users" },
        { label: "Platform admins", value: data.users.platform_admins, href: "/admin/admins" },
      ]
    : [];

  return (
    <>
      <PageTitle title="Overview" />
      {isPending && <Skeleton className="h-28 w-full" />}
      <dl className="grid grid-cols-2 gap-3 md:grid-cols-3">
        {tiles.map((t) => {
          const body = (
            <>
              <dt className="text-[12.5px] text-muted">{t.label}</dt>
              <dd className="mt-1 font-display text-[28px] font-semibold">{t.value}</dd>
            </>
          );
          const cls =
            "block rounded-[var(--radius)] border border-border bg-surface p-4 shadow-[var(--shadow-card)]";
          return t.href ? (
            <Link key={t.label} href={t.href} className={`${cls} hover:bg-surface-2`}>
              {body}
            </Link>
          ) : (
            <div key={t.label} className={cls}>
              {body}
            </div>
          );
        })}
      </dl>
    </>
  );
}
