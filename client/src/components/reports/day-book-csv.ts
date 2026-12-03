/** The Day Book's CSV: every page of R1 under the current filters (D11). */
import * as api from "@/lib/api";
import type { DayBook, DayBookQuery, DayBookVoucher } from "@/lib/api";

import type { CsvValue } from "./csv";

export const CSV_PAGE_SIZE = 500;
export const CSV_MAX_ROWS = 10_000;

export const tooManyRows = (count: number) =>
  `${count} vouchers match, and a CSV holds at most 10,000. Narrow the dates or search, then export again.`;
export const CHANGED_WHILE_EXPORTING =
  "The day book changed while exporting. Please export again.";

export const roleLabel = (v: DayBookVoucher): string =>
  v.role === "cancelled"
    ? "Cancelled"
    : v.role === "cancel_contra"
      ? "Cancel contra"
      : v.role === "reversal"
        ? "Reversal"
        : v.reversed_by
          ? "Reversed"
          : "";

export const partyLabel = (v: DayBookVoucher): string =>
  v.parties > 1 ? `${v.parties} parties` : (v.party ?? "");

export const voucherCount = (n: number) =>
  `${n} ${n === 1 ? "voucher" : "vouchers"}`;

export type DayBookExport =
  | { kind: "done"; book: DayBook; vouchers: DayBookVoucher[] }
  | { kind: "refused"; message: string };

/** Reads every page; a partial or shifting result is refused, never saved. */
export async function fetchWholeDayBook(
  query: Omit<DayBookQuery, "page" | "pageSize">
): Promise<DayBookExport> {
  const get = (page: number) =>
    api.getDayBook({ ...query, page, pageSize: CSV_PAGE_SIZE });
  const book = await get(1);
  if (book.count > CSV_MAX_ROWS)
    return { kind: "refused", message: tooManyRows(book.count) };
  const vouchers = [...book.vouchers];
  const pages = Math.ceil(book.count / CSV_PAGE_SIZE);
  for (let page = 2; page <= pages; page++) {
    const next = await get(page);
    if (next.count !== book.count || next.total !== book.total)
      return { kind: "refused", message: CHANGED_WHILE_EXPORTING };
    vouchers.push(...next.vouchers);
  }
  if (new Set(vouchers.map((v) => v.id)).size !== book.count)
    return { kind: "refused", message: CHANGED_WHILE_EXPORTING };
  return { kind: "done", book, vouchers };
}

/** Header, one row per voucher, then the server's total. */
export const dayBookRows = (
  book: DayBook,
  vouchers: DayBookVoucher[]
): CsvValue[][] => [
  ["Date", "Voucher", "Type", "Party", "Narration", "Status", "Amount"],
  ...vouchers.map((v) => [
    v.date,
    v.number,
    v.type_name,
    partyLabel(v),
    v.narration,
    roleLabel(v),
    v.amount,
  ]),
  ["", "", "", "", `Total (${voucherCount(book.count)})`, "", book.total],
];
