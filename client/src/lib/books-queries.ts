"use client";

/**
 * React Query hooks for the Books screens. Every key starts
 * ["books", companyId], so one company's ledger can never be shown under
 * another, and one invalidation after post/bridge refreshes all of it.
 */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";

import * as api from "@/lib/api";
import type { FinancialYearInput, VoucherStatus } from "@/lib/api";
import { useAuth } from "@/lib/auth/auth-context";
import { bridgeWithReview, postWithReason } from "@/lib/bridge";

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
