"use client";

/** Read-only: admins are granted and revoked by CLI only (plan 0023 AC6). */
import { useQuery } from "@tanstack/react-query";

import { PageTitle, bodyRow, card, headRow, td, th } from "@/components/admin/parts";
import { Skeleton } from "@/components/ui/skeleton";
import { listAdmins } from "@/lib/api/admin";

export function Admins() {
  const { data, isPending } = useQuery({
    queryKey: ["admin", "admins"],
    queryFn: listAdmins,
  });
  return (
    <>
      <PageTitle title="Admins" />
      <p className="text-[13px] text-muted">
        Platform admin access is granted and revoked from the server, not here.
      </p>
      {isPending && <Skeleton className="h-24 w-full" />}
      {data && (
        <div className={card}>
          <table className="w-full text-[13.5px]">
            <thead>
              <tr className={headRow}>
                <th className={th}>Name</th>
                <th className={th}>Email</th>
              </tr>
            </thead>
            <tbody>
              {data.map((a) => (
                <tr key={a.id} className={bodyRow}>
                  <td className={td}>{a.name}</td>
                  <td className={td}>{a.email}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </>
  );
}
