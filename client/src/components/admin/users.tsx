"use client";

import { useState } from "react";
import { keepPreviousData, useQuery, useQueryClient } from "@tanstack/react-query";
import { Ban, Building2, LogOut, RotateCcw, Users } from "lucide-react";
import { toast } from "sonner";

import {
  AdminBadge,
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
  card,
  count,
  headRow,
  shortDate,
  td,
  th,
  useRowLink,
} from "@/components/admin/parts";
import { ReasonDialog } from "@/components/admin/reason-dialog";
import { Dialog } from "@/components/settings/parts";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import * as api from "@/lib/api/admin";
import { ROLE_LABELS } from "@/lib/api/auth-types";
import { cn } from "@/lib/utils";

// `disabled` is treated exactly like `suspended` (AC1)
const isSuspended = (status: string) => status === "suspended" || status === "disabled";
const label = (u: { name?: string | null; email: string }) => u.name || u.email;

/** Suspend / Reactivate for one user, as a dialog. Shared by the list and the detail page. */
function UserStatusDialog({
  user,
  mode,
  impact,
  onDone,
  onClose,
}: {
  user: { id: string; name?: string | null; email: string };
  mode: "suspend" | "reactivate";
  impact: string;
  onDone?: (u: api.AdminUserDetail) => void;
  onClose: () => void;
}) {
  const qc = useQueryClient();
  async function run(action: Promise<api.AdminUserDetail>, done: string) {
    try {
      const updated = await action;
      onDone?.(updated);
      toast.success(done);
    } finally {
      void qc.invalidateQueries({ queryKey: ["admin"] });
    }
  }
  return mode === "suspend" ? (
    <ReasonDialog
      title={`Suspend ${label(user)}?`}
      impact={impact}
      confirmLabel="Suspend user"
      required
      onClose={onClose}
      onConfirm={(reason) => run(api.suspendUser(user.id, reason), "User suspended.")}
    />
  ) : (
    <ReasonDialog
      title={`Reactivate ${label(user)}?`}
      impact="They can sign in again with the same memberships."
      confirmLabel="Reactivate user"
      onClose={onClose}
      onConfirm={(reason) => run(api.reactivateUser(user.id, reason), "User reactivated.")}
    />
  );
}

export function UserList() {
  const rowLink = useRowLink();
  const [q, setQ] = useState("");
  const [status, setStatus] = useState("");
  const [page, setPage] = useState(1);
  const [action, setAction] = useState<{ user: api.AdminUserRow; mode: "suspend" | "reactivate" } | null>(
    null
  );
  const { data, isPending } = useQuery({
    queryKey: ["admin", "users", q, status, page],
    queryFn: () => api.listUsers({ q, status, page }),
    placeholderData: keepPreviousData,
  });

  return (
    <>
      <PageTitle
        title="Users"
        description="Everyone who has signed in to Ledgerline, across all organizations. Open a user to see their memberships, or suspend their access everywhere."
      />
      <ListFilters
        searchLabel="Search by email or name"
        statuses={["active", "invited", "suspended", "disabled"]}
        status={status}
        summary={data ? count(data.total, "user") : undefined}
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
                  <th className={th}>User</th>
                  <th className={cn(th, "hidden sm:table-cell")}>Orgs</th>
                  <th className={cn(th, "hidden lg:table-cell")}>Joined</th>
                  <th className={th}>Status</th>
                  <th className={cn(th, "hidden text-right sm:table-cell")}>Actions</th>
                </tr>
              </thead>
              <tbody>
                {data.items.length === 0 && (
                  <EmptyState
                    colSpan={5}
                    icon={Users}
                    title="No users match."
                    hint="Try another name or email, or clear the status filter."
                  />
                )}
                {data.items.map((u) => {
                  const href = `/admin/users/${u.id}`;
                  const suspended = isSuspended(u.status);
                  // a platform admin can't be suspended (AC3 guard); yourself is refused by the server
                  const canToggle = suspended || !u.is_platform_admin;
                  return (
                    <tr key={u.id} {...rowLink(href)}>
                      <td className={td}>
                        <Identity
                          name={label(u)}
                          sub={u.name ? u.email : undefined}
                          badge={u.is_platform_admin ? <AdminBadge /> : undefined}
                        />
                      </td>
                      <td className={cn(td, "hidden sm:table-cell")}>
                        <span className="inline-flex items-center gap-1.5 text-muted">
                          <Building2 className="size-3.5" />
                          {u.org_count}
                        </span>
                      </td>
                      <td className={cn(td, "hidden whitespace-nowrap text-muted lg:table-cell")}>
                        {shortDate(u.created_at)}
                      </td>
                      <td className={td}>
                        <Status status={u.status} />
                      </td>
                      <td className={cn(td, "hidden sm:table-cell")}>
                        <div className="flex justify-end gap-2 whitespace-nowrap">
                          {canToggle &&
                            (suspended ? (
                              <Button
                                size="sm"
                                variant="outline"
                                onClick={() => setAction({ user: u, mode: "reactivate" })}
                              >
                                <RotateCcw className="size-4" />
                                Reactivate
                              </Button>
                            ) : (
                              <Button
                                size="sm"
                                variant="danger"
                                onClick={() => setAction({ user: u, mode: "suspend" })}
                              >
                                <Ban className="size-4" />
                                Suspend
                              </Button>
                            ))}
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
        <UserStatusDialog
          user={action.user}
          mode={action.mode}
          impact={`${count(action.user.org_count, "org")}. All their sessions end now.`}
          onClose={() => setAction(null)}
        />
      )}
    </>
  );
}

export function UserDetail({ id }: { id: string }) {
  const qc = useQueryClient();
  const rowLink = useRowLink();
  const [dialog, setDialog] = useState<"suspend" | "reactivate" | "end" | null>(null);
  const [busy, setBusy] = useState(false);
  const [endError, setEndError] = useState<string | null>(null);
  const key = ["admin", "user", id];
  const { data: user, isPending } = useQuery({ queryKey: key, queryFn: () => api.getUser(id) });

  if (isPending) return <Skeleton className="h-60 w-full" />;
  if (!user)
    return (
      <>
        <PageTitle title="User not found" back={{ href: "/admin/users", label: "All users" }} />
      </>
    );

  const suspended = isSuspended(user.status);
  const orgs = new Set(user.memberships.map((x) => x.org_id)).size;
  const close = () => setDialog(null);

  async function endSessions() {
    setBusy(true);
    setEndError(null);
    try {
      qc.setQueryData(key, await api.endUserSessions(id));
      toast.success("Sessions ended.");
      close();
    } catch (err) {
      setEndError(api.adminErrorMessage(err));
    } finally {
      setBusy(false);
      void qc.invalidateQueries({ queryKey: ["admin"] });
    }
  }

  return (
    <>
      <PageTitle title={label(user)} back={{ href: "/admin/users", label: "All users" }}>
        <Button
          size="sm"
          variant="outline"
          disabled={user.active_sessions === 0}
          onClick={() => {
            setEndError(null);
            setDialog("end");
          }}
        >
          <LogOut className="size-4" />
          End sessions
        </Button>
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
          <Avatar name={label(user)} size="lg" />
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <span className="font-display text-[18px] font-semibold">{label(user)}</span>
              <Status status={user.status} />
              {user.is_platform_admin && <AdminBadge />}
            </div>
            <p className="text-[13px] text-muted">{user.email}</p>
          </div>
        </div>
        <dl className="mt-4 grid grid-cols-2 gap-4 border-t border-line-soft pt-4 sm:grid-cols-4">
          <Fact label="Joined">{shortDate(user.created_at)}</Fact>
          <Fact label="Organizations">{orgs}</Fact>
          <Fact label="Active sessions">{user.active_sessions}</Fact>
          <Fact label="Access">{suspended ? "Blocked everywhere" : "Can sign in"}</Fact>
        </dl>
      </section>

      {suspended && (
        <SuspensionBanner
          at={user.suspended_at}
          by={user.suspended_by_email}
          reason={user.suspension_reason}
        />
      )}

      <Section
        title="Memberships"
        description="The organizations and companies this person can open, and their role in each."
        flush
      >
        <div className="overflow-x-auto">
          <table className="w-full text-[13.5px]">
            <thead>
              <tr className={headRow}>
                <th className={th}>Organization</th>
                <th className={th}>Company</th>
                <th className={th}>Role</th>
                <th className={th}>Membership</th>
                <th className={cn(th, "text-right")}>
                  <span className="sr-only">Open</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {user.memberships.length === 0 && (
                <EmptyState
                  colSpan={5}
                  icon={Building2}
                  title="No memberships."
                  hint="This person hasn't joined or set up an organization yet."
                />
              )}
              {user.memberships.map((x, i) => {
                const href = `/admin/orgs/${x.org_id}`;
                return (
                  <tr key={`${x.org_id}-${x.company_id}-${i}`} {...rowLink(href)}>
                    <td className={td}>
                      <Identity
                        kind="org"
                        name={x.org_name}
                        badge={x.org_status === "suspended" ? <Status status="suspended" /> : undefined}
                      />
                    </td>
                    <td className={td}>{x.company_name ?? "Whole org"}</td>
                    <td className={td}>{x.role ? ROLE_LABELS[x.role] : "Member"}</td>
                    <td className={td}>
                      <Status status={x.status} />
                    </td>
                    <td className={cn(td, "text-right")}>
                      <ViewButton href={href} label="Open org" />
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </Section>

      {(dialog === "suspend" || dialog === "reactivate") && (
        <UserStatusDialog
          user={user}
          mode={dialog}
          impact={`${count(orgs, "org")}, ${count(user.active_sessions, "active session")}.`}
          onDone={(u) => qc.setQueryData(key, u)}
          onClose={close}
        />
      )}
      {dialog === "end" && (
        <Dialog
          title={`End ${label(user)}'s sessions?`}
          confirmLabel="End sessions"
          confirmTone="danger"
          onConfirm={endSessions}
          onClose={close}
          busy={busy}
          error={endError}
        >
          <p className="text-[13.5px]">
            {count(user.active_sessions, "active session")} will be signed out. They can sign
            in again.
          </p>
        </Dialog>
      )}
    </>
  );
}
