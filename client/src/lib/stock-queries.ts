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
  StockMappingInput,
  StockMappingsQuery,
  StockItemFromLineInput,
  OpeningStockInput,
  StockGroupInput,
  StockGroupPatch,
  StockItemInput,
  StockItemPatch,
  StockItemRow,
  StockQuery,
} from "@/lib/api";
import { useAuth } from "@/lib/auth/auth-context";
import { bookKeys, useCompany, useCompanyQuery } from "@/lib/books-queries";
import { withMastersReason } from "@/lib/masters";
import { stockAccess, stockEnabled } from "@/lib/stock";
import { mappingRefusal } from "@/lib/stock-inbox";

/** SG1 */
export const useStockGroups = (enabled = true) =>
  useCompanyQuery(["stock-groups"], api.listStockGroups, enabled);

/** S1; FY/as-at null → the server's defaults. */
export const useStockItems = (q: StockQuery = {}, enabled = true) =>
  useCompanyQuery(
    ["stock-items", q.fyId ?? null, q.asOf ?? null, q.groupId ?? null],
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

export const useCreateStockGroup = () =>
  useStockMutation(
    (input: StockGroupInput) => api.createStockGroup(input),
    (i) => `Stock group “${i.name}” created`
  );

export const useUpdateStockGroup = () =>
  useStockMutation(
    (i: { id: string; patch: StockGroupPatch }) =>
      api.updateStockGroup(i.id, i.patch),
    () => "Stock group saved"
  );

export const useDeleteStockGroup = () =>
  useStockMutation(
    (i: { id: string; name: string }) => api.deleteStockGroup(i.id),
    (i) => `Stock group “${i.name}” deleted`
  );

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

// ——— inbox stock items (plan 0012b) ——————————————————————————————————

/** T5 */
export const useStockMappings = (q: StockMappingsQuery = {}, enabled = true) =>
  useCompanyQuery(
    ["stock-mappings", q.stockItemId ?? null, q.notStock ?? false, q.partyId ?? null],
    () => api.getStockMappings(q),
    enabled
  );

/**
 * A mapping change: a refusal (403 "only an accountant…", 404, 409, 422) is
 * returned as `{kind: "refused"}` with the server's text. Success refreshes
 * the open documents (the chip comes from the server), the mappings list and
 * stock.
 */
function useMappingMutation<I, T>(fn: (input: I) => Promise<T>) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (
      input: I
    ): Promise<{ kind: "done"; value: T } | { kind: "refused"; message: string }> => {
      try {
        return { kind: "done", value: await fn(input) };
      } catch (err) {
        const message = mappingRefusal(err);
        if (message === null) throw err;
        return { kind: "refused", message };
      }
    },
    onSettled: () => {
      qc.invalidateQueries({ queryKey: ["documents"] });
      qc.invalidateQueries({ queryKey: bookKeys.all });
    },
  });
}

/** T3 */
export const usePutMapping = () =>
  useMappingMutation((input: StockMappingInput) => api.putStockMapping(input));

/** T4 */
export const useForgetMapping = () =>
  useMappingMutation((id: string) => api.deleteStockMapping(id));

/** T6 */
export const useCreateItemFromLine = () =>
  useMappingMutation(
    (i: {
      documentId: string;
      invoiceIndex: number;
      lineIndex: number;
      body: StockItemFromLineInput;
    }) => api.createItemFromLine(i.documentId, i.invoiceIndex, i.lineIndex, i.body)
  );
