"use client";

import Link from "next/link";
import { useState } from "react";
import { keepPreviousData, useQuery } from "@tanstack/react-query";

import {
  PageTitle,
  Pager,
  bodyRow,
  card,
  control,
  headRow,
  td,
  th,
} from "@/components/admin/parts";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import * as api from "@/lib/api/admin";

const TARGETS = ["user", "org", "company", "document", "platform"];

const when = (iso: string) =>
  new Date(iso).toLocaleString("en-GB", { dateStyle: "medium", timeStyle: "short" });

/** The picked days in the viewer's own time zone, both ends included. */
const dayStart = (d: string) => (d ? new Date(`${d}T00:00:00`).toISOString() : "");
const dayEnd = (d: string) => (d ? new Date(`${d}T23:59:59.999`).toISOString() : "");

const targetHref = (a: api.AuditItem) =>
  a.target_type === "user"
    ? `/admin/users/${a.target_id}`
    : a.target_type === "org"
      ? `/admin/orgs/${a.target_id}`
      : null;

const change = (a: api.AuditItem) =>
  [a.before_json, a.after_json]
    .filter(Boolean)
    .map((v) => JSON.stringify(v))
    .join(" → ");

export function AuditLog() {
  const [filters, setFilters] = useState<api.AuditFilters>({ page: 1 });
  const { data, isPending } = useQuery({
    queryKey: ["admin", "audit", filters],
    queryFn: () => api.listAudit(filters),
    placeholderData: keepPreviousData,
  });
  const { data: admins } = useQuery({
    queryKey: ["admin", "admins"],
    queryFn: api.listAdmins,
  });

  function apply(form: HTMLFormElement) {
    const f = new FormData(form);
    const v = (name: string) => String(f.get(name) ?? "").trim();
    setFilters({
      target_type: v("target_type"),
      target_id: v("target_id"),
      actor_user_id: v("actor_user_id"),
      action: v("action"),
      from: dayStart(v("from")),
      to: dayEnd(v("to")),
      page: 1,
    });
  }

  const select = (name: string, label: string, all: string, options: [string, string][]) => (
    <label className="block text-[12px] font-medium text-muted">
      {label}
      <select name={name} className={`${control} mt-1 block`} defaultValue="">
        <option value="">{all}</option>
        {options.map(([value, text]) => (
          <option key={value} value={value}>
            {text}
          </option>
        ))}
      </select>
    </label>
  );
  const input = (name: string, label: string, type = "text") => (
    <label className="block text-[12px] font-medium text-muted">
      {label}
      <input name={name} type={type} className={`${control} mt-1 block`} />
    </label>
  );

  return (
    <>
      <PageTitle title="Audit" />
      <form
        className="flex flex-wrap items-end gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          apply(e.currentTarget);
        }}
      >
        {select("action", "Action", "All actions", api.AUDIT_ACTIONS.map((a) => [a, a]))}
        {select("target_type", "Target type", "All targets", TARGETS.map((t) => [t, t]))}
        {input("target_id", "Target ID")}
        {select(
          "actor_user_id",
          "Actor",
          "Anyone",
          (admins ?? []).map((a) => [a.id, a.email])
        )}
        {input("from", "From", "date")}
        {input("to", "To", "date")}
        <Button type="submit" variant="outline" size="sm">
          Apply
        </Button>
      </form>
      {isPending && <Skeleton className="h-40 w-full" />}
      {data && (
        <>
          <div className={card}>
            <table className="w-full text-[13px]">
              <thead>
                <tr className={headRow}>
                  <th className={th}>When</th>
                  <th className={th}>Actor</th>
                  <th className={th}>Action</th>
                  <th className={th}>Target</th>
                  <th className={th}>Reason</th>
                  <th className={th}>Change</th>
                </tr>
              </thead>
              <tbody>
                {data.items.length === 0 && (
                  <tr>
                    <td colSpan={6} className="px-4 py-10 text-center text-muted">
                      No matching entries.
                    </td>
                  </tr>
                )}
                {data.items.map((a) => {
                  const href = targetHref(a);
                  const target = `${a.target_type} ${a.target_id}`;
                  return (
                    <tr key={a.id} className={bodyRow}>
                      <td className={`${td} whitespace-nowrap`}>{when(a.created_at)}</td>
                      <td className={td}>{a.actor_label}</td>
                      <td className={td}>{a.action}</td>
                      <td className={`${td} break-all`}>
                        {href ? (
                          <Link href={href} className="text-brand hover:underline">
                            {target}
                          </Link>
                        ) : (
                          target
                        )}
                      </td>
                      <td className={`${td} break-words`}>{a.reason ?? "—"}</td>
                      <td className={`${td} break-all font-mono text-[11.5px] text-muted`}>
                        {change(a) || "—"}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          <Pager
            total={data.total}
            page={data.page}
            pageSize={data.page_size}
            onPage={(page) => setFilters((f) => ({ ...f, page }))}
          />
        </>
      )}
    </>
  );
}
