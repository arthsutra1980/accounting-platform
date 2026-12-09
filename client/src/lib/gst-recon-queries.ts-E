"use client";

/** React Query hooks for Reconciliation (plan 0018 D5). Keys sit under ["books", companyId]. */
import { useMutation, useQueryClient } from "@tanstack/react-query";

import * as api from "@/lib/api";
import type { ReconActionInput, ReconDetailQuery, ReconUploadInput } from "@/lib/api";
import { bookKeys, useCompanyQuery } from "@/lib/books-queries";

export const useReconRuns = (period: string) =>
  useCompanyQuery(["gst-recon-runs", period], () => api.listReconRuns(period), !!period);

export const useReconRun = (runId: string, q: ReconDetailQuery, enabled = true) =>
  useCompanyQuery(
    ["gst-recon-run", runId, q.outcome || null, q.flag || null, q.q?.trim() || null, q.page ?? 1, q.pageSize ?? null],
    () => api.getReconRun(runId, q),
    !!runId && enabled
  );

/** Upload → a new run. Errors are shown inline by the form (409/422 text). */
export function useCreateReconRun() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (i: ReconUploadInput) => api.createReconRun(i),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: bookKeys.all });
    },
  });
}

/** An action changes the run's results and summary, and what 3B would show. */
export function useReconAction(runId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (i: { resultId: string; input: ReconActionInput }) =>
      api.postReconAction(runId, i.resultId, i.input),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: bookKeys.all });
    },
  });
}
