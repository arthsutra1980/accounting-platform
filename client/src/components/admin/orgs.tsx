"use client";

import { useState } from "react";
import { keepPreviousData, useQuery, useQueryClient } from "@tanstack/react-query";
import { Ban, Building2, Landmark, RotateCcw, Users } from "lucide-react";
import { toast } from "sonner";

import {
  Avatar,
  EmptyState,
  Fact,
  Identity,
  ListFilters,
  PageTitle,
  Pager,
  Section,
  Status,
  SuspensionBanner,
  ViewButton,
  bodyRow,
  card,
  count,
  headRow,
  shortDate,
  td,
  th,
  useRowLink,
} from "@/components/admin/parts";
import { ReasonDialog } from "@/components/admin/reason-dialog";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import * as api from "@/lib/api/admin";
import { ROLE_LABELS } from "@/lib/api/auth-types";
import { cn } from "@/lib/utils";

/** Suspend / Reactivate for one org, as a dialog. Shared by the list and the detail page. */
function OrgStatusDialog({
  org,
  mode,
  members,
  onDone,
  onClose,
}: {
  org: { id: string; name: string };
  mode: "suspend" | "reactivate";
  members: number;
  onDone?: (o: api.AdminOrgDetail) => void;
  onClose: () => void;
}) {
  const qc = useQueryClient();
  async function run(action: Promise<api.AdminOrgDetail>, done: string) {
    try {
      const updated = await action;
      onDone?.(updated);
      toast.success(done);
    } finally {
      // lists, counts and audit are stale; after a refusal, so is this page
      void qc.invalidateQueries({ queryKey: ["admin"] });
    }
  }
  return mode === "suspend" ? (
    <ReasonDialog
      title={`Suspend ${org.name}?`}
      impact={`${count(members, "member")} will be signed out, OCR paused.`}
      confirmLabel="Suspend organization"
      required
      onClose={onClose}
      onConfirm={(reason) => run(api.suspendOrg(org.id, reason), "Organization suspended.")}
    />
  ) : (
    <ReasonDialog
      title={`Reactivate ${org.name}?`}
      impact="Members can sign in again and paused OCR carries on."
      confirmLabel="Reactivate organization"
      onClose={onClose}
      onConfirm={(reason) => run(api.reactivateOrg(org.id, reason), "Organization reactivated.")}
    />
  );
}

export function OrgList() {
  const rowLink = useRowLink();
  const [q, setQ] = useState("");
  const [status, setStatus] = useState("");
  const [page, setPage] = useState(1);
  const [action, setAction] = useState<{ org: api.AdminOrgRow; mode: "suspend" | "reactivate" } | null>(
    null
  );
  const { data, isPending } = useQuery({
    queryKey: ["admin", "orgs", q, status, page],
    queryFn: () => api.listOrgs({ q, status, page }),
    placeholderData: keepPreviousData,
  });

  return (
    <>
      <PageTitle
        title="Organizations"
        description="Every tenant on Ledgerline. Open one to see its companies and members, or suspend the whole organization."
      />
      <ListFilters
        searchLabel="Search by name"
        statuses={["active", "suspended"]}
        status={status}
        summary={data ? count(data.total, "organization") : undefined}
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
                  <th className={cn(th, "hidden xl:table-cell")}>Created</th>
                  <th className={th}>Status</th>
                  <th className={cn(th, "hidden text-right sm:table-cell")}>Actions</th>
                </tr>
              </thead>
              <tbody>
                {data.items.length === 0 && (
                  <EmptyState
                    colSpan={6}
                    icon={Building2}
                    title="No organizations match."
                    hint="Try another name, or clear the status filter."
                  />
                )}
                {data.items.map((o) => {
                  const href = `/admin/orgs/${o.id}`;
                  const suspended = o.status === "suspended";
                  return (
                    <tr key={o.id} {...rowLink(href)}>
                      <td className={td}>
                        <Identity kind="org" name={o.name} sub={o.org_type === "ca_firm" ? "CA firm" : "Business"} />
                      </td>
                      <td className={td}>
                        <span className="inline-flex items-center gap-1.5 text-muted">
                          <Landmark className="size-3.5" />
                          {o.company_count}
                        </span>
                      </td>
                      <td className={td}>
                        <span className="inline-flex items-center gap-1.5 text-muted">
                          <Users className="size-3.5" />
                          {o.member_count}
                        </span>
                      </td>
                      <td className={cn(td, "hidden whitespace-nowrap text-muted xl:table-cell")}>
                        {shortDate(o.created_at)}
                      </td>
                      <td className={td}>
                        <Status status={o.status} />
                      </td>
                      <td className={cn(td, "hidden sm:table-cell")}>
                        <div className="flex justify-end gap-2 whitespace-nowrap">
                          {suspended ? (
                            <Button
                              size="sm"
                              variant="outline"
                              onClick={() => setAction({ org: o, mode: "reactivate" })}
                            >
                              <RotateCcw className="size-4" />
                              Reactivate
                            </Button>
                          ) : (
                            <Button
                              size="sm"
                              variant="danger"
                              onClick={() => setAction({ org: o, mode: "suspend" })}
                            >
                              <Ban className="size-4" />
                              Suspend
                            </Button>
                          )}
                          <ViewButton href={href} />
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          <Pager total={data.total} page={data.page} pageSize={data.page_size} onPage={setPage} />
        </>
      )}
      {action && (
        <OrgStatusDialog
          org={action.org}
          mode={action.mode}
          members={action.org.member_count}
          onClose={() => setAction(null)}
        />
      )}
    </>
  );
}

export function OrgDetail({ id }: { id: string }) {
  const qc = useQueryClient();
  const rowLink = useRowLink();
  const [dialog, setDialog] = useState<"suspend" | "reactivate" | null>(null);
  const key = ["admin", "org", id];
  const { data: org, isPending } = useQuery({ queryKey: key, queryFn: () => api.getOrg(id) });

  if (isPending) return <Skeleton className="h-60 w-full" />;
  if (!org)
    return <PageTitle title="Organization not found" back={{ href: "/admin/orgs", label: "All organizations" }} />;

  const suspended = org.status === "suspended";
  const members = new Set(org.members.map((m) => m.user_id)).size;
  const companyName = (companyId: string | null) =>
    companyId === null
      ? "Whole org"
      : (org.companies.find((c) => c.id === companyId)?.name ?? "—");

  return (
    <>
      <PageTitle title={org.name} back={{ href: "/admin/orgs", label: "All organizations" }}>
        {suspended ? (
          <Button size="sm" onClick={() => setDialog("reactivate")}>
            <RotateCcw className="size-4" />
            Reactivate
          </Button>
        ) : (
          <Button size="sm" variant="danger" onClick={() => setDialog("suspend")}>
            <Ban className="size-4" />
            Suspend
          </Button>
        )}
      </PageTitle>

      <section className={cn(card, "p-5")}>
        <div className="flex flex-wrap items-center gap-4">
          <Avatar name={org.name} kind="org" size="lg" />
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <span className="font-display text-[18px] font-semibold">{org.name}</span>
              <Status status={org.status} />
            </div>
            <p className="text-[13px] text-muted">
              {org.org_type === "ca_firm" ? "CA firm" : "Business"} · Created {shortDate(org.created_at)}
            </p>
          </div>
        </div>
        <dl className="mt-4 grid grid-cols-2 gap-4 border-t border-line-soft pt-4 sm:grid-cols-4">
          <Fact label="Companies">{org.companies.length}</Fact>
          <Fact label="Members">{members}</Fact>
          <Fact label="Access">{suspended ? "Blocked" : "Open"}</Fact>
          <Fact label="OCR">{suspended ? "Paused" : "Running"}</Fact>
        </dl>
      </section>

      {suspended && (
        <SuspensionBanner at={org.suspended_at} by={org.suspended_by_email} reason={org.suspension_reason} />
      )}

      <Section title="Companies" description="Sets of books in this organization." flush>
        <div className="overflow-x-auto">
          <table className="w-full text-[13.5px]">
            <thead>
              <tr className={headRow}>
                <th className={th}>Company</th>
                <th className={th}>GSTIN</th>
                <th className={th}>Created</th>
              </tr>
            </thead>
            <tbody>
              {org.companies.length === 0 && (
                <EmptyState colSpan={3} icon={Landmark} title="No companies." />
              )}
              {org.companies.map((c) => (
                <tr key={c.id} className={bodyRow}>
                  <td className={td}>
                    <span className="font-medium">{c.name}</span>
                  </td>
                  <td className={cn(td, "font-mono text-[12.5px]", !c.gstin && "font-sans text-muted")}>
                    {c.gstin || "No GSTIN"}
                  </td>
                  <td className={cn(td, "text-muted")}>{shortDate(c.created_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Section>

      <Section
        title="Members"
        description="Open a member to see all their organizations or suspend them everywhere."
        flush
      >
        <div className="overflow-x-auto">
          <table className="w-full text-[13.5px]">
            <thead>
              <tr className={headRow}>
                <th className={th}>Member</th>
                <th className={th}>Company</th>
                <th className={th}>Role</th>
                <th className={th}>Membership</th>
                <th className={th}>Account</th>
                <th className={cn(th, "text-right")}>
                  <span className="sr-only">Open</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {org.members.length === 0 && <EmptyState colSpan={6} icon={Users} title="No members." />}
              {org.members.map((m, i) => {
                const href = `/admin/users/${m.user_id}`;
                return (
                  <tr key={`${m.user_id}-${m.company_id}-${i}`} {...rowLink(href)}>
                    <td className={td}>
                      <Identity name={m.name || m.email} sub={m.name ? m.email : undefined} />
                    </td>
                    <td className={td}>{companyName(m.company_id)}</td>
                    <td className={td}>{m.role ? ROLE_LABELS[m.role] : "Member"}</td>
                    <td className={td}>
                      <Status status={m.membership_status} />
                    </td>
                    <td className={td}>
                      <Status status={m.user_status} />
                    </td>
                    <td className={cn(td, "text-right")}>
                      <ViewButton href={href} />
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </Section>

      {dialog && (
        <OrgStatusDialog
          org={org}
          mode={dialog}
          members={members}
          onDone={(o) => qc.setQueryData(key, o)}
          onClose={() => setDialog(null)}
        />
      )}
    </>
  );
}
