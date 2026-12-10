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
  CompanyPatch,
  CreateLedgerInput,
  EntryIntent,
  FinancialYearInput,
  Ledger,
  OpeningBalancesInput,
  VoucherInvoiceEdit,
  VoucherStatus,
} from "@/lib/api";
import { useAuth } from "@/lib/auth/auth-context";
import { bridgeWithReview, postWithReason } from "@/lib/bridge";
import {
  createLedgerOrReason,
  withReason,
  previewOrReason,
  saveEntry,
  type SaveMode,
} from "@/lib/entry";

export const bookKeys = {
  all: ["books"] as const,
  company: (c: string | null) => ["books", c] as const,
};

export function useCompanyQuery<T>(
  parts: readonly unknown[],
  queryFn: () => Promise<T>,
  enabled = true,
  quietStatuses?: number[],
) {
  const { activeCompany } = useAuth();
  const companyId = activeCompany?.id ?? null;
  return useQuery({
    queryKey: [...bookKeys.company(companyId), ...parts],
    queryFn,
    enabled: !!companyId && enabled,
    ...(quietStatuses ? { meta: { quietStatuses }, retry: false } : {}),
  });
}

export const useFinancialYears = () =>
  useCompanyQuery(["financial-years"], api.listFinancialYears);

export const useTrialBalance = (fyId: string | null) =>
  useCompanyQuery(
    ["trial-balance", fyId],
    () => api.getTrialBalance(fyId!),
    !!fyId,
  );

/** `invoiceNo` is the server's normalised contains-match (plan 0018 A-C5). */
export const useVouchers = (status?: VoucherStatus, invoiceNo?: string) =>
  useCompanyQuery(["vouchers", status ?? "all", invoiceNo?.trim() ?? ""], () =>
    api.listVouchers(status, invoiceNo),
  );

/**
 * Plan 0018 A6: the suppliers of a purchase entry (shares M2's cache key), so
 * the builder knows whether the chosen one is a Regular (GSTIN) supplier.
 */
export const useSupplierParties = (fyId: string | null, enabled: boolean) =>
  useCompanyQuery(
    ["parties", fyId],
    () => api.listParties(fyId),
    enabled && !!fyId,
  );

/** Edit a draft's invoice fields; a refusal is an outcome shown inline. */
export function useUpdateVoucherInvoice() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (input: { id: string; patch: VoucherInvoiceEdit }) =>
      withReason(api.updateVoucherInvoice(input.id, input.patch)),
    onSuccess: (outcome) => {
      if (outcome.kind === "done") toast.success("Invoice details saved");
    },
    onSettled: () => qc.invalidateQueries({ queryKey: bookKeys.all }),
  });
}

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

/** Cancel / reverse a posted voucher (plan 0013 D3). Refusals are outcomes. */
export function useCorrectVoucher() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (
      input:
        | { kind: "cancel"; id: string; reason: string }
        | {
            kind: "reverse";
            id: string;
            reason: string;
            reversal_date: string;
          },
    ) =>
      withReason(
        input.kind === "cancel"
          ? api.cancelVoucher(input.id, { reason: input.reason })
          : api.reverseVoucher(input.id, {
              reason: input.reason,
              reversal_date: input.reversal_date,
            }),
      ),
    // cancel answers the original (now cancelled); reverse answers the new
    // reversal voucher
    onSuccess: (outcome, input) => {
      if (outcome.kind !== "done") return;
      const number = outcome.value.number ?? "";
      toast.success(
        input.kind === "cancel"
          ? `Cancelled ${number}`.trim()
          : `Reversed — reversal voucher ${number} posted`.replace("  ", " "),
      );
    },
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
  const settled: EntryIntent | null = settledKey
    ? JSON.parse(settledKey)
    : null;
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
        old ? [...old, outcome.ledger] : [outcome.ledger],
      );
      // a supplier's reverse-charge default pre-ticks the purchase box (E-C4)
      void qc.invalidateQueries({
        queryKey: [...bookKeys.company(activeCompany?.id ?? null), "parties"],
      });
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

// ——— company setup (plan 0010) ——————————————————————————————————————

/** K1: the active company's profile + whether its books are set up. */
export const useCompany = () => useCompanyQuery(["company"], api.getCompany);

export function useUpdateCompany() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (patch: CompanyPatch) => withReason(api.updateCompany(patch)),
    onSuccess: (outcome) => {
      if (outcome.kind === "done") toast.success("Company saved");
    },
    onSettled: () => qc.invalidateQueries({ queryKey: bookKeys.all }),
  });
}

/** K6 — only fetched once a year is expanded. */
export const usePeriods = (fyId: string | null) =>
  useCompanyQuery(["periods", fyId], () => api.listPeriods(fyId!), !!fyId);

/** Any FY/period change: years, periods, opening and the books' status. */
function usePeriodMutation<I, T>(
  fn: (input: I) => Promise<T>,
  success?: (input: I) => string,
) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (input: I) => withReason(fn(input)),
    onSuccess: (outcome, input) => {
      if (outcome.kind === "done" && success) toast.success(success(input));
    },
    onSettled: () => qc.invalidateQueries({ queryKey: bookKeys.all }),
  });
}

export const useSetUpYear = () =>
  usePeriodMutation(
    (input: FinancialYearInput) => api.createFinancialYear(input),
    (input) => `${input.label} created`,
  );

export const usePeriodLock = () =>
  usePeriodMutation(
    (i: { fyId: string; month: number; lock: boolean; reason?: string }) =>
      (i.lock ? api.lockPeriod : api.unlockPeriod)(i.fyId, i.month, i.reason),
    (i) => (i.lock ? "Month locked" : "Month unlocked"),
  );

export const useCloseYear = () =>
  usePeriodMutation(
    (i: { fyId: string; newFyId: string }) =>
      api.closeFinancialYear(i.fyId, i.newFyId),
    () => "Year closed; opening balances carried forward",
  );

export const useFinalLockYear = () =>
  usePeriodMutation(
    (i: { fyId: string; confirm_label: string; reason: string }) =>
      api.lockFinancialYear(i.fyId, {
        confirm_label: i.confirm_label,
        reason: i.reason,
      }),
    () => "Year finally locked",
  );

/** K7 */
export const useOpeningBalances = (fyId: string | null) =>
  useCompanyQuery(
    ["opening-balances", fyId],
    () => api.getOpeningBalances(fyId!),
    !!fyId,
  );

/** K8 — the response (with the server's difference) replaces the cached K7. */
export function useSetOpeningBalances(fyId: string | null) {
  const qc = useQueryClient();
  const { activeCompany } = useAuth();
  return useMutation({
    mutationFn: (input: OpeningBalancesInput) =>
      withReason(api.setOpeningBalances(fyId!, input)),
    onSuccess: (outcome) => {
      if (outcome.kind !== "done") return;
      qc.setQueryData(
        [
          ...bookKeys.company(activeCompany?.id ?? null),
          "opening-balances",
          fyId,
        ],
        outcome.value,
      );
      toast.success("Opening balances saved");
    },
    onSettled: () => qc.invalidateQueries({ queryKey: bookKeys.all }),
  });
}

/**
 * Plan 0018 B4: the original invoice a note is being raised against — its
 * items, GST lines and `note_balance` pre-fill the form and show what is left.
 */
export const useOriginalVoucher = (id: string) =>
  useCompanyQuery(["voucher", id], () => api.getVoucher(id), !!id);
