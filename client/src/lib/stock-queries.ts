"use client";

/**
 * React Query hooks for Stock (plan 0012). Keys live under
 * ["books", companyId] so a post/cancel/reverse refreshes stock figures, and a
 * stock change refreshes the books (opening voucher, trial balance).
 */
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";

import * as api from "@/lib/api";
import type {
  MovementsQuery,
  OpeningStockInput,
  StockItemInput,
  StockItemPatch,
  StockItemRow,
  StockQuery,
} from "@/lib/api";
import { useAuth } from "@/lib/auth/auth-context";
import { bookKeys, useCompany, useCompanyQuery } from "@/lib/books-queries";
import { withMastersReason } from "@/lib/masters";
import { stockAccess, stockEnabled } from "@/lib/stock";

/** S1; FY/as-at null → the server's defaults. */
export const useStockItems = (q: StockQuery = {}, enabled = true) =>
  useCompanyQuery(
    ["stock-items", q.fyId ?? null, q.asOf ?? null],
    () => api.getStockItems(q),
    enabled
  );

/** S6 GET */
export const useOpeningStock = (enabled = true) =>
  useCompanyQuery(["opening-stock"], api.getOpeningStock, enabled);

/** S7 — only once an item is chosen. */
export const useStockMovements = (itemId: string | null, q: MovementsQuery) =>
  useCompanyQuery(
    ["stock-movements", itemId, q.fyId ?? null, q.from ?? null, q.to ?? null],
    () => api.getStockMovements(itemId!, q),
    !!itemId
  );

/**
 * K1 `stock_enabled`: `undefined` while the company is loading (callers hide
 * stock UI until it is known to be on).
 */
export function useStockEnabled(): boolean | undefined {
  const company = useCompany();
  if (!company.data) return undefined;
  return stockEnabled(company.data);
}

/** What the caller may change (UI mirror of the server's permissions). */
export function useStockAccess() {
  const { activeCompany, activeOrg } = useAuth();
  return stockAccess(activeCompany?.role ?? activeOrg?.role);
}

/** Any stock change: refusals come back inline; success refreshes Books. */
function useStockMutation<I, T>(
  fn: (input: I) => Promise<T>,
  success: (input: I, value: T) => string
) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (input: I) => withMastersReason(fn(input)),
    onSuccess: (outcome, input) => {
      if (outcome.kind === "done") toast.success(success(input, outcome.value));
    },
    onSettled: () => qc.invalidateQueries({ queryKey: bookKeys.all }),
  });
}

export const useCreateStockItem = () =>
  useStockMutation(
    (input: StockItemInput) => api.createStockItem(input),
    (_i, item: StockItemRow) => `Stock item “${item.name}” added`
  );

export const useUpdateStockItem = () =>
  useStockMutation(
    (i: { id: string; patch: StockItemPatch }) =>
      api.updateStockItem(i.id, i.patch),
    () => "Stock item saved"
  );

export const useDeleteStockItem = () =>
  useStockMutation(
    (i: { id: string; name: string }) => api.deleteStockItem(i.id),
    (i) => `Stock item “${i.name}” deleted`
  );

export const useSetOpeningStock = () =>
  useStockMutation(
    (input: OpeningStockInput) => api.setOpeningStock(input),
    () => "Opening stock saved"
  );
