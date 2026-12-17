"use client";

/** Plan 0023 AC7 Phase B: stuck and failed OCR jobs across tenants. */
import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, FileText, RotateCw } from "lucide-react";
import { toast } from "sonner";

import {
  EmptyState,
  PageTitle,
  Status,
  bodyRow,
  card,
  control,
  headRow,
  td,
  th,
} from "@/components/admin/parts";
import { Dialog, Notice } from "@/components/settings/parts";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import * as api from "@/lib/api/admin";

const STATES: { value: api.JobState; label: string }[] = [
  { value: "all_open", label: "Stuck and failed" },
  { value: "stuck", label: "Stuck" },
  { value: "failed", label: "Failed" },
];

function idle(seconds: number): string {
  const m = Math.floor(seconds / 60);
  if (m < 60) return `${m} min`;
  const h = Math.floor(m / 60);
  if (h < 48) return `${h} h ${m % 60} min`;
  return `${Math.floor(h / 24)} days`;
}

export function Jobs() {
  const qc = useQueryClient();
  const [state, setState] = useState<api.JobState>("all_open");
  const [orgId, setOrgId] = useState("");
  const [confirm, setConfirm] = useState<api.AdminJob | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const { data: orgs } = useQuery({
    queryKey: ["admin", "org-options"],
    queryFn: api.listOrgOptions,
  });
  const { data, isPending } = useQuery({
    queryKey: ["admin", "jobs", state, orgId],
    queryFn: () => api.listJobs({ state, org_id: orgId || undefined }),
  });

  function close() {
    setConfirm(null);
    setError(null);
  }

  async function requeue(job: api.AdminJob) {
    setBusy(true);
    setError(null);
    try {
      await api.requeueDocument(job);
      toast.success("Document re-queued.");
      close();
    } catch (err) {
      setError(api.adminErrorMessage(err));
    } finally {
      setBusy(false);
      // after a refusal the row is out of date too
      void qc.invalidateQueries({ queryKey: ["admin"] });
    }
  }

  return (
    <>
      <PageTitle
        title="Jobs"
        description="Invoice reads that are stuck or have used up their attempts, across every organization. Re-queue one to read it again."
      >
        <div className="flex flex-wrap gap-2">
          <select
            name="state"
            aria-label="Job state"
            className={control}
            value={state}
            onChange={(e) => setState(e.target.value as api.JobState)}
          >
            {STATES.map((s) => (
              <option key={s.value} value={s.value}>
                {s.label}
              </option>
            ))}
          </select>
          <select
            name="org"
            aria-label="Organization"
            className={control}
            value={orgId}
            onChange={(e) => setOrgId(e.target.value)}
          >
            <option value="">All organizations</option>
            {orgs?.map((o) => (
              <option key={o.id} value={o.id}>
                {o.name}
              </option>
            ))}
          </select>
        </div>
      </PageTitle>
      {isPending && <Skeleton className="h-40 w-full" />}
      {data?.capped && (
        <Notice tone="warn">
          Only the first 500 jobs are shown. Filter by organization to see the rest.
        </Notice>
      )}
      {data && (
        <div className={card}>
          <table className="w-full text-[13.5px]">
            <thead>
              <tr className={headRow}>
                <th className={th}>Document</th>
                <th className={th}>Organization</th>
                <th className={th}>Status</th>
                <th className={th}>Attempts</th>
                <th className={th}>Idle</th>
                <th className={`${th} text-right`}>Actions</th>
              </tr>
            </thead>
            <tbody>
              {data.items.length === 0 && (
                <EmptyState
                  colSpan={6}
                  icon={CheckCircle2}
                  title="No stuck or failed jobs match."
                  hint="Every invoice read is either done or still within its retries."
                />
              )}
              {data.items.map((j) => (
                <tr key={j.document_id} className={bodyRow}>
                  <td className={td}>
                    <span className="flex items-center gap-2 font-medium">
                      <FileText className="size-4 shrink-0 text-muted-2" />
                      <span className="max-w-[16rem] truncate" title={j.filename}>
                        {j.filename}
                      </span>
                    </span>
                  </td>
                  <td className={td}>
                    <div className="flex flex-wrap items-center gap-1.5">
                      {j.org_name}
                      {j.org_status === "suspended" && <Status status="suspended" />}
                    </div>
                    <div className="text-[12px] text-muted">{j.company_name}</div>
                  </td>
                  <td className={td}>
                    <Status status={j.status} />
                    {j.last_error_code && (
                      <div className="mt-1 font-mono text-[11px] text-muted">{j.last_error_code}</div>
                    )}
                  </td>
                  <td className={td}>{j.extraction_attempts}</td>
                  <td className={`${td} whitespace-nowrap`}>{idle(j.idle_for_seconds)}</td>
                  <td className={`${td} whitespace-nowrap text-right`}>
                    {j.org_status === "suspended" ? (
                      <span className="text-[12px] text-muted">Org suspended</span>
                    ) : (
                      <Button size="sm" variant="outline" onClick={() => setConfirm(j)}>
                        <RotateCw className="size-4" />
                        Re-queue
                      </Button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {confirm && (
        <Dialog
          title="Re-queue document?"
          confirmLabel="Re-queue document"
          onConfirm={() => void requeue(confirm)}
          onClose={close}
          busy={busy}
          error={error}
        >
          <p className="text-[13.5px]">
            {confirm.filename} ({confirm.company_name}) will be read again, with the attempt
            count reset to 0.
          </p>
        </Dialog>
      )}
    </>
  );
}
