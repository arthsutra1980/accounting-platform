"use client";

/**
 * React Query hooks for the Reports (plan 0014, R1–R3). Keys live under
 * ["books", companyId], so a post / cancel / reverse refreshes every report.
 */
import type {
  BalanceSheetQuery,
  DayBookQuery,
  ProfitAndLossQuery,
} from "@/lib/api";
import * as api from "@/lib/api";
import { useCompanyQuery } from "@/lib/books-queries";

/** R1; FY / dates unset → the server's defaults. */
export const useDayBook = (q: DayBookQuery = {}) =>
  useCompanyQuery(
    [
      "report-day-book",
      q.fyId || null,
      q.from || null,
      q.to || null,
      q.q || null,
      q.includeCancelled ?? true,
      q.page ?? 1,
      q.pageSize ?? null,
    ],
    () => api.getDayBook(q)
  );

/** R2 */
export const useProfitAndLoss = (q: ProfitAndLossQuery = {}) =>
  useCompanyQuery(
    ["report-profit-and-loss", q.fyId || null, q.from || null, q.to || null],
    () => api.getProfitAndLoss(q)
  );

/** R3 */
export const useBalanceSheet = (q: BalanceSheetQuery = {}) =>
  useCompanyQuery(["report-balance-sheet", q.fyId || null, q.asOf || null], () =>
    api.getBalanceSheet(q)
  );
