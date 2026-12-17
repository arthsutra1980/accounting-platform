"use client";

import Link from "next/link";
import { useState } from "react";
import { keepPreviousData, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";

import {
  ListFilters,
  PageTitle,
  Pager,
  Status,
  SuspensionBanner,
  bodyRow,
  card,
  count,
  headRow,
  shortDate,
  td,
  th,
} from "@/components/admin/parts";
import { ReasonDialog } from "@/components/admin/reason-dialog";
import { Panel } from "@/components/settings/parts";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import * as api from "@/lib/api/admin";
import { ROLE_LABELS } from "@/lib/api/auth-types";

export function OrgList() {
  const [q, setQ] = useState("");
  const [status, setStatus] = useState("");
  const [page, setPage] = useState(1);
  const { data, isPending } = useQuery({
    queryKey: ["admin", "orgs", q, status, page],
    queryFn: () => api.listOrgs({ q, status, page }),
    placeholderData: keepPreviousData,
  });

  return (
    <>
      <PageTitle title="Organizations" />
      <ListFilters
        searchLabel="Search by name"
        statuses={["active", "suspended"]}
        status={status}
        onSearch={(v) => {
          setQ(v);
          setPage(1);
        }}
        onStatus={(v) => {
          setStatus(v);
          setPage(1);
        }}
      />
      {isPending && <Skeleton className="h-40 w-full" />}
      {data && (
        <>
          <div className={card}>
            <table className="w-full text-[13.5px]">
              <thead>
                <tr className={headRow}>
                  <th className={th}>Organization</th>
                  <th className={th}>Companies</th>
                  <th className={th}>Members</th>
                  <th className={th}>Created</th>
                  <th className={th}>Status</th>
                </tr>
              </thead>
              <tbody>
                {data.items.length === 0 && (
                  <tr>
                    <td colSpan={5} className="px-4 py-10 text-center text-muted">
                      No organizations match.
                    </td>
                  </tr>
                )}
                {data.items.map((o) => (
                  <tr key={o.id} className={bodyRow}>
                    <td className={td}>
                      <Link href={`/admin/orgs/${o.id}`} className="font-medium text-brand hover:underline">
                        {o.name}
                      </Link>
                    </td>
                    <td className={td}>{o.company_count}</td>
                    <td className={td}>{o.member_count}</td>
                    <td className={td}>{shortDate(o.created_at)}</td>
                    <td className={td}>
                      <Status status={o.status} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <Pager total={data.total} page={data.page} pageSize={data.page_size} onPage={setPage} />
        </>
      )}
    </>
  );
}

export function OrgDetail({ id }: { id: string }) {
  const qc = useQueryClient();
  const [dialog, setDialog] = useState<"suspend" | "reactivate" | null>(null);
  const key = ["admin", "org", id];
  const { data: org, isPending } = useQuery({ queryKey: key, queryFn: () => api.getOrg(id) });

  if (isPending) return <Skeleton className="h-60 w-full" />;
  if (!org) return <p className="text-sm text-muted">Organization not found.</p>;

  const suspended = org.status === "suspended";
  const members = new Set(org.members.map((m) => m.user_id)).size;
  const companyName = (companyId: string | null) =>
    companyId === null
      ? "Whole org"
      : (org.companies.find((c) => c.id === companyId)?.name ?? "—");

  async function run(action: Promise<api.AdminOrgDetail>, done: string) {
    try {
      qc.setQueryData(key, await action);
      toast.success(done);
    } finally {
      // lists, counts and audit are stale; after a refusal, so is this page
      void qc.invalidateQueries({ queryKey: ["admin"] });
    }
  }

  return (
    <>
      <PageTitle title={org.name}>
        {suspended ? (
          <Button size="sm" onClick={() => setDialog("reactivate")}>
            Reactivate
          </Button>
        ) : (
          <Button size="sm" variant="danger" onClick={() => setDialog("suspend")}>
            Suspend
          </Button>
        )}
      </PageTitle>
      <p className="flex items-center gap-2 text-[13px] text-muted">
        <Status status={org.status} /> Created {shortDate(org.created_at)}
      </p>
      {suspended && (
        <SuspensionBanner at={org.suspended_at} by={org.suspended_by_email} reason={org.suspension_reason} />
      )}

      <Panel title="Companies">
        <ul className="divide-y divide-line-soft text-[13.5px]">
          {org.companies.length === 0 && <li className="text-muted">No companies.</li>}
          {org.companies.map((c) => (
            <li key={c.id} className="flex flex-wrap justify-between gap-2 py-2">
              <span className="font-medium">{c.name}</span>
              <span className="text-muted">
                {c.gstin || "No GSTIN"} · {shortDate(c.created_at)}
              </span>
            </li>
          ))}
        </ul>
      </Panel>

      <div className={card}>
        <table className="w-full text-[13.5px]">
          <thead>
            <tr className={headRow}>
              <th className={th}>Member</th>
              <th className={th}>Company</th>
              <th className={th}>Role</th>
              <th className={th}>Membership</th>
              <th className={th}>Account</th>
            </tr>
          </thead>
          <tbody>
            {org.members.map((m, i) => (
              <tr key={`${m.user_id}-${m.company_id}-${i}`} className={bodyRow}>
                <td className={td}>
                  <Link href={`/admin/users/${m.user_id}`} className="font-medium text-brand hover:underline">
                    {m.name}
                  </Link>
                  <div className="text-[12px] text-muted">{m.email}</div>
                </td>
                <td className={td}>{companyName(m.company_id)}</td>
                <td className={td}>{m.role ? ROLE_LABELS[m.role] : "Member"}</td>
                <td className={td}>
                  <Status status={m.membership_status} />
                </td>
                <td className={td}>
                  <Status status={m.user_status} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {dialog === "suspend" && (
        <ReasonDialog
          title={`Suspend ${org.name}?`}
          impact={`${count(members, "member")} will be signed out, OCR paused.`}
          confirmLabel="Suspend organization"
          required
          onClose={() => setDialog(null)}
          onConfirm={(reason) => run(api.suspendOrg(id, reason), "Organization suspended.")}
        />
      )}
      {dialog === "reactivate" && (
        <ReasonDialog
          title={`Reactivate ${org.name}?`}
          impact="Members can sign in again and paused OCR carries on."
          confirmLabel="Reactivate organization"
          onClose={() => setDialog(null)}
          onConfirm={(reason) => run(api.reactivateOrg(id, reason), "Organization reactivated.")}
        />
      )}
    </>
  );
}
