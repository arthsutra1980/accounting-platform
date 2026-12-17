"use client";

import Link from "next/link";
import { useState } from "react";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { ArrowUpRight, ScrollText, Terminal } from "lucide-react";

import {
  EmptyState,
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

const day = (iso: string) =>
  new Date(iso).toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" });
const time = (iso: string) =>
  new Date(iso).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" });

/** The picked days in the viewer's own time zone, both ends included. */
const dayStart = (d: string) => (d ? new Date(`${d}T00:00:00`).toISOString() : "");
const dayEnd = (d: string) => (d ? new Date(`${d}T23:59:59.999`).toISOString() : "");

const targetHref = (a: api.AuditItem) =>
  a.target_type === "user"
    ? `/admin/users/${a.target_id}`
    : a.target_type === "org"
      ? `/admin/orgs/${a.target_id}`
      : null;

/** "org.suspend" → tone by verb, so suspensions stand out in the log. */
const actionTone = (action: string) =>
  /suspend|revoke/.test(action)
    ? "bg-danger-bg text-danger-fg"
    : /reactivate|grant/.test(action)
      ? "bg-success-bg text-success-fg"
      : "bg-surface-muted text-fg";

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
      <PageTitle
        title="Audit log"
        description="Every action taken from this console or the admin command line: who did it, to what, and why."
      />
      <form
        className="flex flex-wrap items-end gap-2 rounded-[var(--radius)] border border-border bg-surface p-3 shadow-[var(--shadow-card)]"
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
                  <th className={th}>When · by</th>
                  <th className={th}>Action</th>
                  <th className={th}>Target</th>
                  <th className={th}>Details</th>
                </tr>
              </thead>
              <tbody>
                {data.items.length === 0 && (
                  <EmptyState
                    colSpan={4}
                    icon={ScrollText}
                    title="No matching entries."
                    hint="Widen the dates or clear a filter."
                  />
                )}
                {data.items.map((a) => {
                  const href = targetHref(a);
                  const target = `${a.target_type} ${a.target_id.slice(0, 8)}…`;
                  return (
                    <tr key={a.id} className={bodyRow}>
                      <td className={`${td} max-w-[13rem]`}>
                        <div className="whitespace-nowrap">
                          {day(a.created_at)}{" "}
                          <span className="text-muted">{time(a.created_at)}</span>
                        </div>
                        <div className="truncate text-[12px] text-muted" title={a.actor_label}>
                          {a.actor_label === "cli" ? (
                            <span className="inline-flex items-center gap-1">
                              <Terminal className="size-3" /> Command line
                            </span>
                          ) : (
                            <>by {a.actor_label}</>
                          )}
                        </div>
                      </td>
                      <td className={td}>
                        <span
                          className={`inline-flex whitespace-nowrap rounded-full px-2.5 py-0.5 font-mono text-[11.5px] font-medium ${actionTone(a.action)}`}
                        >
                          {a.action}
                        </span>
                      </td>
                      <td className={td}>
                        {href ? (
                          <Link
                            href={href}
                            title={a.target_id}
                            className="inline-flex items-center gap-1 whitespace-nowrap rounded-md border border-border bg-surface px-2 py-1 text-[12px] font-medium text-fg transition-colors hover:border-brand/40 hover:bg-brand-subtle/40"
                          >
                            <span className="capitalize">{target}</span>
                            <ArrowUpRight className="size-3.5 text-muted" />
                          </Link>
                        ) : (
                          <span title={a.target_id} className="whitespace-nowrap capitalize text-muted">
                            {target}
                          </span>
                        )}
                      </td>
                      <td className={`${td} min-w-[11rem] max-w-[24rem]`}>
                        {a.reason ? (
                          <p className="break-words">{a.reason}</p>
                        ) : (
                          <p className="text-muted">No reason given</p>
                        )}
                        {change(a) && (
                          <details className="mt-1 text-[12px]">
                            <summary className="cursor-pointer select-none text-muted hover:text-fg">
                              Show change
                            </summary>
                            <code className="mt-1 block break-all rounded-md bg-surface-2 px-2 py-1.5 font-mono text-[11px] text-muted">
                              {change(a)}
                            </code>
                          </details>
                        )}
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
