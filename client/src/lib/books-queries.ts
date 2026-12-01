"use client";

/**
 * React Query hooks for the Books screens. Every key starts
 * ["books", companyId], so one company's ledger can never be shown under
 * another, and one invalidation after post/bridge refreshes all of it.
 */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { toast } from "sonner";

import * as api from "@/lib/api";
import type {
  CreateLedgerInput,
  EntryIntent,
  FinancialYearInput,
  Ledger,
  VoucherStatus,
} from "@/lib/api";
import { useAuth } from "@/lib/auth/auth-context";
import { bridgeWithReview, postWithReason } from "@/lib/bridge";
import {
  createLedgerOrReason,
  previewOrReason,
  saveEntry,
  type SaveMode,
} from "@/lib/entry";

export const bookKeys = {
  all: ["books"] as const,
  company: (c: string | null) => ["books", c] as const,
};

function useCompanyQuery<T>(
  parts: readonly unknown[],
  queryFn: () => Promise<T>,
  enabled = true
) {
  const { activeCompany } = useAuth();
  const companyId = activeCompany?.id ?? null;
  return useQuery({
    queryKey: [...bookKeys.company(companyId), ...parts],
    queryFn,
    enabled: !!companyId && enabled,
  });
}

export const useFinancialYears = () =>
  useCompanyQuery(["financial-years"], api.listFinancialYears);

export const useTrialBalance = (fyId: string | null) =>
  useCompanyQuery(
    ["trial-balance", fyId],
    () => api.getTrialBalance(fyId!),
    !!fyId
  );

export const useVouchers = (status?: VoucherStatus) =>
  useCompanyQuery(["vouchers", status ?? "all"], () =>
    api.listVouchers(status)
  );

export const useVoucher = (id: string) =>
  useCompanyQuery(["voucher", id], () => api.getVoucher(id));

export const useLedgers = () => useCompanyQuery(["ledgers"], api.listLedgers);

export const useVoucherTypes = () =>
  useCompanyQuery(["voucher-types"], api.listVoucherTypes);

export function usePostVoucher() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: postWithReason,
    onSuccess: (voucher) =>
      toast.success(`Posted ${voucher.number ?? "voucher"}`),
    // also after a failure: the voucher may have changed under us. The inbox
    // shows voucher statuses, so it goes stale too.
    onSettled: () =>
      Promise.all([
        qc.invalidateQueries({ queryKey: bookKeys.all }),
        qc.invalidateQueries({ queryKey: ["documents"] }),
      ]),
  });
}

export function useBridgeDocument() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: bridgeWithReview,
    onSettled: () =>
      Promise.all([
        qc.invalidateQueries({ queryKey: bookKeys.all }),
        qc.invalidateQueries({ queryKey: ["documents"] }),
      ]),
  });
}

export function useCreateFinancialYear() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (input: FinancialYearInput) => api.createFinancialYear(input),
    onSuccess: (fy) => toast.success(`Financial year ${fy.label} created`),
    onSettled: () => qc.invalidateQueries({ queryKey: bookKeys.all }),
  });
}

// ——— manual entry (plan 0009) ———————————————————————————————————————

export const useAccountGroups = () =>
  useCompanyQuery(["account-groups"], api.listAccountGroups);

/** Wait between keystrokes before asking the server for a new preview. */
export const PREVIEW_DEBOUNCE_MS = 300;

/** `value` once it has stopped changing for `ms` (null until the first settles). */
function useDebounced(value: string | null, ms: number): string | null {
  const [settled, setSettled] = useState<string | null>(null);
  useEffect(() => {
    const t = setTimeout(() => setSettled(value), ms);
    return () => clearTimeout(t);
  }, [value, ms]);
  return settled;
}

/**
 * The server-composed preview for an intent, ≈300 ms after the user stops
 * typing. `null` (incomplete for its type) sends nothing. A 404/422 comes back
 * as `{kind: "refused"}` so it is shown inline, never toasted per keystroke.
 * `settling` is true while what is on screen is not yet for the current intent.
 */
export function useEntryPreview(intent: EntryIntent | null) {
  const key = intent ? JSON.stringify(intent) : null;
  const settledKey = useDebounced(key, PREVIEW_DEBOUNCE_MS);
  const settled: EntryIntent | null = settledKey ? JSON.parse(settledKey) : null;
  const { activeCompany } = useAuth();
  const companyId = activeCompany?.id ?? null;
  const query = useQuery({
    queryKey: [...bookKeys.company(companyId), "entry-preview", settledKey],
    queryFn: () => previewOrReason(settled!),
    enabled: !!companyId && !!settled,
    // keep the last preview on screen while the next one loads (no flicker)
    placeholderData: (previous) => previous,
  });
  return {
    ...query,
    data: key ? query.data : undefined,
    settling: key !== settledKey || query.isFetching || query.isPlaceholderData,
  };
}

export function useCreateLedger() {
  const qc = useQueryClient();
  const { activeCompany } = useAuth();
  return useMutation({
    mutationFn: (input: CreateLedgerInput) => createLedgerOrReason(input),
    onSuccess: (outcome) => {
      if (outcome.kind !== "created") return;
      const key = [...bookKeys.company(activeCompany?.id ?? null), "ledgers"];
      // in the list at once, so the picker can select it before the refetch
      qc.setQueryData<Ledger[]>(key, (old) =>
        old ? [...old, outcome.ledger] : [outcome.ledger]
      );
      return qc.invalidateQueries({ queryKey: key });
    },
  });
}

/** Save draft, or Save & post (post only for `vouchers:post` holders). */
export function useSaveEntry() {
  const qc = useQueryClient();
  const { activeCompany, activeOrg } = useAuth();
  const role = activeCompany?.role ?? activeOrg?.role;
  return useMutation({
    mutationFn: ({ intent, mode }: { intent: EntryIntent; mode: SaveMode }) =>
      saveEntry(intent, mode, role),
    onSuccess: (outcome) => {
      if (outcome.kind !== "saved") return;
      if (outcome.posted)
        toast.success(`Posted ${outcome.voucher.number ?? "voucher"}`);
      else if (!outcome.postError) toast.success("Draft saved");
    },
    // vouchers, trial balance, and a nominal ledger the server may have created
    onSettled: () => qc.invalidateQueries({ queryKey: bookKeys.all }),
  });
}
