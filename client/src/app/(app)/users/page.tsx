"use client";

import { useRouter } from "next/navigation";
import { useEffect, useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Loader2, Mail, ShieldAlert, UserPlus } from "lucide-react";
import { toast } from "sonner";

import { Skeleton } from "@/components/ui/skeleton";
import * as auth from "@/lib/api/auth";
import {
  ASSIGNABLE_ROLES,
  ROLE_LABELS,
  type InviteGrant,
  type Member,
  type MembershipStatus,
  type Role,
} from "@/lib/api/auth-types";
import { useAuth } from "@/lib/auth/auth-context";
import { cn } from "@/lib/utils";

const STATUS_STYLES: Record<MembershipStatus, string> = {
  active: "bg-success-bg text-success-fg",
  invited: "bg-warning-bg text-warning-fg",
  revoked: "bg-danger-bg text-danger-fg",
};

function StatusPill({ status }: { status: MembershipStatus }) {
  return (
    <span
      className={cn(
        "inline-flex items-center rounded-full px-2.5 py-0.5 text-[11px] font-semibold capitalize",
        STATUS_STYLES[status]
      )}
    >
      {status}
    </span>
  );
}

const selectCls =
  "rounded-lg border border-border bg-surface px-2 py-1 text-[13px] text-fg focus:border-brand focus:outline-none focus:ring-2 focus:ring-brand-tint disabled:opacity-50";

export default function UsersPage() {
  const { activeOrg, isAdmin, isLoading } = useAuth();
  const router = useRouter();
  const qc = useQueryClient();
  const orgId = activeOrg?.id ?? null;
  const [inviteOpen, setInviteOpen] = useState(false);

  // non-admins can't open this screen (F3.1)
  useEffect(() => {
    if (!isLoading && !isAdmin) router.replace("/invoices");
  }, [isLoading, isAdmin, router]);

  const membersKey = ["members", orgId] as const;
  const { data: members, isPending } = useQuery({
    queryKey: membersKey,
    queryFn: () => auth.listMembers(orgId!),
    enabled: !!orgId && isAdmin,
  });

  const patch = useMutation({
    mutationFn: (v: {
      membershipId: string;
      patch: { role?: Role; company_id?: string; status?: "revoked" };
    }) => auth.patchMember(orgId!, v.membershipId, v.patch),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: membersKey });
      toast.success("Access updated.");
    },
  });

  const resend = useMutation({
    mutationFn: (invId: string) => auth.resendInvite(orgId!, invId),
    onSuccess: () => toast.success("Invitation resent."),
  });

  if (!isAdmin) {
    return (
      <div className="grid place-items-center py-20 text-center text-sm text-muted">
        <ShieldAlert className="mb-3 size-8 text-muted-2" />
        You don&apos;t have access to this screen.
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="font-display text-[25px] font-semibold leading-tight">
            Users &amp; access
          </h1>
          <p className="mt-1 max-w-[70ch] text-[14px] text-muted">
            Invite your team and control who can see each company in{" "}
            <b className="text-fg">{activeOrg?.name}</b>. Workers accept with
            their Google account; revoking access takes effect immediately.
          </p>
        </div>
        <button
          onClick={() => setInviteOpen(true)}
          className="flex items-center gap-2 rounded-[10px] bg-brand px-4 py-2.5 text-[13.5px] font-semibold text-brand-fg shadow-[var(--shadow-card)] hover:bg-brand-hover"
        >
          <UserPlus className="size-4" /> Invite worker
        </button>
      </div>

      <div className="overflow-x-auto rounded-[var(--radius)] border border-border bg-surface shadow-[var(--shadow-card)]">
        <table className="w-full text-[13.5px]">
          <thead>
            <tr className="border-b border-border text-left text-[12px] uppercase tracking-wide text-muted-2">
              <th className="px-4 py-3 font-semibold">User</th>
              <th className="px-4 py-3 font-semibold">Company</th>
              <th className="px-4 py-3 font-semibold">Role</th>
              <th className="px-4 py-3 font-semibold">Status</th>
              <th className="px-4 py-3 text-right font-semibold">Actions</th>
            </tr>
          </thead>
          <tbody>
            {isPending ? (
              Array.from({ length: 3 }).map((_, i) => (
                <tr key={i} className="border-b border-line-soft">
                  <td className="px-4 py-3" colSpan={5}>
                    <Skeleton className="h-6 w-full" />
                  </td>
                </tr>
              ))
            ) : !members || members.length === 0 ? (
              <tr>
                <td
                  colSpan={5}
                  className="px-4 py-14 text-center text-sm text-muted"
                >
                  No team members yet. Invite your first worker to get started.
                </td>
              </tr>
            ) : (
              members.map((m) => (
                <MemberRow
                  key={m.membership_id}
                  member={m}
                  companies={activeOrg?.companies ?? []}
                  busy={patch.isPending || resend.isPending}
                  onRole={(role) =>
                    patch.mutate({ membershipId: m.membership_id, patch: { role } })
                  }
                  onCompany={(company_id) =>
                    patch.mutate({
                      membershipId: m.membership_id,
                      patch: { company_id },
                    })
                  }
                  onRevoke={() => {
                    if (
                      confirm(
                        `Revoke ${m.user.name}'s access to ${m.company_name ?? "the org"}? They lose access immediately.`
                      )
                    )
                      patch.mutate({
                        membershipId: m.membership_id,
                        patch: { status: "revoked" },
                      });
                  }}
                />
              ))
            )}
          </tbody>
        </table>
      </div>

      {inviteOpen && (
        <InviteDialog
          companies={activeOrg?.companies ?? []}
          onClose={() => setInviteOpen(false)}
          onInvited={() => {
            setInviteOpen(false);
            qc.invalidateQueries({ queryKey: membersKey });
          }}
          orgId={orgId!}
        />
      )}
    </div>
  );
}

function MemberRow({
  member: m,
  companies,
  busy,
  onRole,
  onCompany,
  onRevoke,
}: {
  member: Member;
  companies: { id: string; name: string }[];
  busy: boolean;
  onRole: (role: Role) => void;
  onCompany: (companyId: string) => void;
  onRevoke: () => void;
}) {
  const revoked = m.status === "revoked";
  return (
    <tr className="border-b border-line-soft last:border-0">
      <td className="px-4 py-3">
        <div className="font-medium text-fg">{m.user.name}</div>
        <div className="text-[12px] text-muted">{m.user.email}</div>
      </td>
      <td className="px-4 py-3">
        {companies.length > 0 ? (
          <select
            aria-label="Company"
            className={selectCls}
            value={m.company_id ?? ""}
            disabled={busy || revoked}
            onChange={(e) => onCompany(e.target.value)}
          >
            {m.company_id === null && <option value="">Whole org</option>}
            {companies.map((c) => (
              <option key={c.id} value={c.id}>
                {c.name}
              </option>
            ))}
          </select>
        ) : (
          <span className="text-muted">{m.company_name ?? "Whole org"}</span>
        )}
      </td>
      <td className="px-4 py-3">
        <select
          aria-label="Role"
          className={selectCls}
          value={m.role}
          disabled={busy || revoked}
          onChange={(e) => onRole(e.target.value as Role)}
        >
          {/* keep the current role selectable even if org_admin */}
          {!ASSIGNABLE_ROLES.includes(m.role) && (
            <option value={m.role}>{ROLE_LABELS[m.role]}</option>
          )}
          {ASSIGNABLE_ROLES.map((r) => (
            <option key={r} value={r}>
              {ROLE_LABELS[r]}
            </option>
          ))}
        </select>
      </td>
      <td className="px-4 py-3">
        <StatusPill status={m.status} />
      </td>
      <td className="px-4 py-3 text-right">
        {!revoked && (
          <button
            onClick={onRevoke}
            disabled={busy}
            className="text-[13px] font-medium text-muted hover:text-danger-fg disabled:opacity-50"
          >
            Revoke
          </button>
        )}
      </td>
    </tr>
  );
}

function InviteDialog({
  companies,
  orgId,
  onClose,
  onInvited,
}: {
  companies: { id: string; name: string }[];
  orgId: string;
  onClose: () => void;
  onInvited: () => void;
}) {
  const [email, setEmail] = useState("");
  // company_id -> role (only granted companies are included)
  const [grants, setGrants] = useState<Record<string, Role>>({});

  const selected = useMemo<InviteGrant[]>(
    () =>
      Object.entries(grants).map(([company_id, role]) => ({ company_id, role })),
    [grants]
  );

  const invite = useMutation({
    mutationFn: () => auth.invite(orgId, { email: email.trim(), roles: selected }),
    onSuccess: () => {
      toast.success(`Invitation sent to ${email.trim()}.`);
      onInvited();
    },
  });

  const canSend =
    /.+@.+\..+/.test(email.trim()) && selected.length > 0 && !invite.isPending;

  function toggle(companyId: string) {
    setGrants((g) => {
      const next = { ...g };
      if (next[companyId]) delete next[companyId];
      else next[companyId] = "accountant";
      return next;
    });
  }

  return (
    <div
      className="fixed inset-0 z-50 grid place-items-center bg-black/30 p-4"
      onMouseDown={onClose}
      role="dialog"
      aria-modal="true"
      aria-label="Invite worker"
    >
      <div
        className="w-full max-w-md rounded-[16px] border border-border bg-surface p-6 shadow-2xl"
        onMouseDown={(e) => e.stopPropagation()}
      >
        <h2 className="flex items-center gap-2 font-display text-[18px] font-semibold">
          <Mail className="size-4 text-brand" /> Invite a worker
        </h2>
        <p className="mt-1 text-[13px] text-muted">
          They&apos;ll get a link to accept with Google. Grant one or more
          companies and pick their role in each.
        </p>

        <label className="mt-4 block">
          <span className="text-[12px] font-medium text-muted">
            Work email
          </span>
          <input
            autoFocus
            type="email"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            placeholder="worker@firm.com"
            className="mt-1.5 w-full rounded-[9px] border border-border bg-surface px-3 py-2.5 text-[14px] focus:border-brand focus:outline-none focus:ring-2 focus:ring-brand-tint"
          />
        </label>

        <div className="mt-4">
          <span className="text-[12px] font-medium text-muted">
            Company access &amp; role
          </span>
          <div className="mt-1.5 space-y-2">
            {companies.length === 0 && (
              <p className="text-[13px] text-muted">
                No companies yet — add one first.
              </p>
            )}
            {companies.map((c) => {
              const on = !!grants[c.id];
              return (
                <div
                  key={c.id}
                  className={cn(
                    "flex items-center gap-2 rounded-lg border px-3 py-2",
                    on ? "border-brand bg-brand-tint" : "border-border"
                  )}
                >
                  <input
                    type="checkbox"
                    checked={on}
                    onChange={() => toggle(c.id)}
                    className="size-4 accent-[var(--brand)]"
                    aria-label={`Grant ${c.name}`}
                  />
                  <span className="flex-1 text-[13.5px] font-medium">
                    {c.name}
                  </span>
                  <select
                    className={selectCls}
                    disabled={!on}
                    value={grants[c.id] ?? "accountant"}
                    onChange={(e) =>
                      setGrants((g) => ({
                        ...g,
                        [c.id]: e.target.value as Role,
                      }))
                    }
                  >
                    {ASSIGNABLE_ROLES.map((r) => (
                      <option key={r} value={r}>
                        {ROLE_LABELS[r]}
                      </option>
                    ))}
                  </select>
                </div>
              );
            })}
          </div>
        </div>

        <div className="mt-6 flex items-center justify-end gap-2">
          <button
            onClick={onClose}
            className="rounded-[9px] border border-border px-4 py-2 text-[13.5px] font-medium text-fg hover:bg-surface-2"
          >
            Cancel
          </button>
          <button
            onClick={() => invite.mutate()}
            disabled={!canSend}
            className="flex items-center gap-2 rounded-[9px] bg-brand px-4 py-2 text-[13.5px] font-semibold text-brand-fg hover:bg-brand-hover disabled:opacity-50"
          >
            {invite.isPending && <Loader2 className="size-4 animate-spin" />}
            Send invite
          </button>
        </div>
      </div>
    </div>
  );
}
