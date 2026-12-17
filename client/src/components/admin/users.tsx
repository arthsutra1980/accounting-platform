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
import { Dialog } from "@/components/settings/parts";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import * as api from "@/lib/api/admin";
import { ROLE_LABELS } from "@/lib/api/auth-types";

export function UserList() {
  const [q, setQ] = useState("");
  const [status, setStatus] = useState("");
  const [page, setPage] = useState(1);
  const { data, isPending } = useQuery({
    queryKey: ["admin", "users", q, status, page],
    queryFn: () => api.listUsers({ q, status, page }),
    placeholderData: keepPreviousData,
  });

  return (
    <>
      <PageTitle title="Users" />
      <ListFilters
        searchLabel="Search by email or name"
        statuses={["active", "invited", "suspended", "disabled"]}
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
                  <th className={th}>User</th>
                  <th className={th}>Organizations</th>
                  <th className={th}>Created</th>
                  <th className={th}>Status</th>
                </tr>
              </thead>
              <tbody>
                {data.items.length === 0 && (
                  <tr>
                    <td colSpan={4} className="px-4 py-10 text-center text-muted">
                      No users match.
                    </td>
                  </tr>
                )}
                {data.items.map((u) => (
                  <tr key={u.id} className={bodyRow}>
                    <td className={td}>
                      <Link href={`/admin/users/${u.id}`} className="font-medium text-brand hover:underline">
                        {u.name || u.email}
                      </Link>
                      {u.is_platform_admin && (
                        <span className="ml-2 text-[11px] font-semibold text-muted">Platform admin</span>
                      )}
                      <div className="text-[12px] text-muted">{u.email}</div>
                    </td>
                    <td className={td}>{u.org_count}</td>
                    <td className={td}>{shortDate(u.created_at)}</td>
                    <td className={td}>
                      <Status status={u.status} />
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

export function UserDetail({ id }: { id: string }) {
  const qc = useQueryClient();
  const [dialog, setDialog] = useState<"suspend" | "reactivate" | "end" | null>(null);
  const [busy, setBusy] = useState(false);
  const [endError, setEndError] = useState<string | null>(null);
  const key = ["admin", "user", id];
  const { data: user, isPending } = useQuery({ queryKey: key, queryFn: () => api.getUser(id) });

  if (isPending) return <Skeleton className="h-60 w-full" />;
  if (!user) return <p className="text-sm text-muted">User not found.</p>;

  // `disabled` is treated exactly like `suspended` (AC1)
  const suspended = user.status === "suspended" || user.status === "disabled";
  const orgs = new Set(user.memberships.map((x) => x.org_id)).size;
  const close = () => setDialog(null);

  async function run(action: Promise<api.AdminUserDetail>, done: string) {
    try {
      qc.setQueryData(key, await action);
      toast.success(done);
    } finally {
      void qc.invalidateQueries({ queryKey: ["admin"] });
    }
  }

  async function endSessions() {
    setBusy(true);
    setEndError(null);
    try {
      await run(api.endUserSessions(id), "Sessions ended.");
      close();
    } catch (err) {
      setEndError(api.adminErrorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <PageTitle title={user.name || user.email}>
        <div className="flex gap-2">
          <Button
            size="sm"
            variant="outline"
            disabled={user.active_sessions === 0}
            onClick={() => {
              setEndError(null);
              setDialog("end");
            }}
          >
            End sessions
          </Button>
          {suspended ? (
            <Button size="sm" onClick={() => setDialog("reactivate")}>
              Reactivate
            </Button>
          ) : (
            <Button size="sm" variant="danger" onClick={() => setDialog("suspend")}>
              Suspend
            </Button>
          )}
        </div>
      </PageTitle>
      <p className="flex flex-wrap items-center gap-2 text-[13px] text-muted">
        <Status status={user.status} /> {user.email} · Created {shortDate(user.created_at)} ·{" "}
        {count(user.active_sessions, "active session")}
        {user.is_platform_admin && " · Platform admin"}
      </p>
      {suspended && (
        <SuspensionBanner
          at={user.suspended_at}
          by={user.suspended_by_email}
          reason={user.suspension_reason}
        />
      )}

      <div className={card}>
        <table className="w-full text-[13.5px]">
          <thead>
            <tr className={headRow}>
              <th className={th}>Organization</th>
              <th className={th}>Company</th>
              <th className={th}>Role</th>
              <th className={th}>Membership</th>
            </tr>
          </thead>
          <tbody>
            {user.memberships.length === 0 && (
              <tr>
                <td colSpan={4} className="px-4 py-10 text-center text-muted">
                  No memberships.
                </td>
              </tr>
            )}
            {user.memberships.map((x, i) => (
              <tr key={`${x.org_id}-${x.company_id}-${i}`} className={bodyRow}>
                <td className={td}>
                  <Link href={`/admin/orgs/${x.org_id}`} className="font-medium text-brand hover:underline">
                    {x.org_name}
                  </Link>{" "}
                  {x.org_status === "suspended" && <Status status="suspended" />}
                </td>
                <td className={td}>{x.company_name ?? "Whole org"}</td>
                <td className={td}>{x.role ? ROLE_LABELS[x.role] : "Member"}</td>
                <td className={td}>
                  <Status status={x.status} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {dialog === "suspend" && (
        <ReasonDialog
          title={`Suspend ${user.name || user.email}?`}
          impact={`${count(orgs, "org")}, ${count(user.active_sessions, "active session")}.`}
          confirmLabel="Suspend user"
          required
          onClose={close}
          onConfirm={(reason) => run(api.suspendUser(id, reason), "User suspended.")}
        />
      )}
      {dialog === "reactivate" && (
        <ReasonDialog
          title={`Reactivate ${user.name || user.email}?`}
          impact="They can sign in again with the same memberships."
          confirmLabel="Reactivate user"
          onClose={close}
          onConfirm={(reason) => run(api.reactivateUser(id, reason), "User reactivated.")}
        />
      )}
      {dialog === "end" && (
        <Dialog
          title={`End ${user.name || user.email}'s sessions?`}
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
