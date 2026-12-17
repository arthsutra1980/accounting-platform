"use client";

/** Read-only: admins are granted and revoked by CLI only (plan 0023 AC6). */
import { useQuery } from "@tanstack/react-query";
import { Terminal } from "lucide-react";

import {
  AdminBadge,
  Identity,
  PageTitle,
  ViewButton,
  bodyRow,
  card,
  headRow,
  td,
  th,
} from "@/components/admin/parts";
import { Skeleton } from "@/components/ui/skeleton";
import { listAdmins } from "@/lib/api/admin";

export function Admins() {
  const { data, isPending } = useQuery({
    queryKey: ["admin", "admins"],
    queryFn: listAdmins,
  });
  return (
    <>
      <PageTitle
        title="Admins"
        description="People who can open this admin console. Access is granted and revoked from the server, not here."
      />
      <div className="flex items-start gap-3 rounded-[var(--radius)] border border-border bg-surface-2/60 px-4 py-3 text-[13px]">
        <Terminal className="mt-0.5 size-4 shrink-0 text-muted" />
        <div className="min-w-0 space-y-1">
          <p className="text-muted">On the server, run:</p>
          <code className="block break-all rounded-md bg-fg px-2.5 py-1.5 font-mono text-[12px] text-surface">
            python -m app.admin_cli grant someone@example.com
          </code>
          <p className="text-[12px] text-muted">
            They must have signed in once. Use <code className="font-mono">revoke</code> to remove
            access.
          </p>
        </div>
      </div>
      {isPending && <Skeleton className="h-24 w-full" />}
      {data && (
        <div className={card}>
          <table className="w-full text-[13.5px]">
            <thead>
              <tr className={headRow}>
                <th className={th}>Admin</th>
                <th className={`${th} text-right`}>
                  <span className="sr-only">Open</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {data.map((a) => (
                <tr key={a.id} className={bodyRow}>
                  <td className={td}>
                    <Identity name={a.name || a.email} sub={a.name ? a.email : undefined} badge={<AdminBadge />} />
                  </td>
                  <td className={`${td} text-right`}>
                    <ViewButton href={`/admin/users/${a.id}`} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </>
  );
}
