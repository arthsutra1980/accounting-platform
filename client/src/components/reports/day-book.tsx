"use client";

import Link from "next/link";
import { useState } from "react";
import { BookOpen } from "lucide-react";

import { EmptyPanel } from "@/components/books/page-parts";
import { PILL, SearchBox, SELECT, TH, THEAD_ROW } from "@/components/masters/parts";
import { Button } from "@/components/ui/button";
import type { DayBook, DayBookRole, DayBookVoucher } from "@/lib/api";
import { useAuth } from "@/lib/auth/auth-context";
import { listInvoiceNo } from "@/lib/books";
import { statementRefusal } from "@/lib/masters";
import { money } from "@/lib/money";
import { useDayBook } from "@/lib/report-queries";
import { cn, formatDisplayDate } from "@/lib/utils";

import { csvFilename, downloadCsv } from "./csv";
import {
  CSV_MAX_ROWS,
  dayBookRows,
  fetchWholeDayBook,
  partyLabel,
  roleLabel,
  tooManyRows,
  voucherCount,
} from "./day-book-csv";
import { reportSearch, SEARCH_MAX, type DayBookParams } from "./params";
import { ReportShell } from "./report-shell";
import { useSearchText } from "./use-search-text";

export const DAY_BOOK_PAGE_SIZE = 100;

const show = (iso: string) => formatDisplayDate(iso) || iso;

/**
 * Day Book (R1): every voucher that hit the journal in a range, paged by the
 * server. Search, the cancelled-pairs toggle, count and total are the
 * server's; all filters live in the URL.
 */
export function DayBookView({
  params,
  onChange,
}: {
  params: DayBookParams;
  onChange: (next: DayBookParams) => void;
}) {
  const { activeCompany } = useAuth();
  const includeCancelled = params.include_cancelled !== "false";
  const page = Number(params.page || 1);
  const report = useDayBook({
    fyId: params.fy,
    from: params.from,
    to: params.to,
    q: params.q,
    includeCancelled,
    page,
    pageSize: DAY_BOOK_PAGE_SIZE,
  });
  const [text, setText] = useSearchText(params.q, (q) =>
    onChange({ ...params, q, page: "" })
  );
  const [exporting, setExporting] = useState(false);
  // an export refusal belongs to the filters it was asked under
  const filtersKey = reportSearch({ ...params, page: "" });
  const [refused, setRefused] = useState({ key: "", message: "" });

  async function exportCsv(data: DayBook) {
    const refuse = (message: string) =>
      setRefused({ key: filtersKey, message });
    if (data.count > CSV_MAX_ROWS) return refuse(tooManyRows(data.count));
    refuse("");
    setExporting(true);
    try {
      const out = await fetchWholeDayBook({
        fyId: data.fy_id,
        from: data.from,
        to: data.to,
        q: params.q,
        includeCancelled,
      });
      if (out.kind === "refused") refuse(out.message);
      else
        downloadCsv(
          csvFilename("day-book", activeCompany?.name, data.from, data.to),
          dayBookRows(out.book, out.vouchers)
        );
    } catch (err) {
      refuse(
        statementRefusal(err) ?? "Couldn't export the day book. Please try again."
      );
    } finally {
      setExporting(false);
    }
  }

  return (
    <ReportShell
      title="Day book"
      what="the day book"
      description={
        <>
          Every posted voucher of{" "}
          <b className="text-fg">{activeCompany?.name ?? "this company"}</b> in
          date order, including cancellations and reversals.
        </>
      }
      params={params}
      onChange={onChange}
      dates={[
        { key: "from", label: "From" },
        { key: "to", label: "To" },
      ]}
      resetOnChange={{ page: "" }}
      clearPatch={{ q: "", include_cancelled: "" }}
      onClear={() => setText("")}
      filters={
        <>
          <SearchBox
            value={text}
            onChange={(v) => setText(v.slice(0, SEARCH_MAX))}
            maxLength={SEARCH_MAX}
            placeholder="Voucher no, type, narration or party…"
            label="Search vouchers"
          />
          <label className={cn(SELECT, "inline-flex items-center gap-2 font-medium")}>
            <input
              type="checkbox"
              name="hide_cancelled"
              checked={!includeCancelled}
              onChange={(e) =>
                onChange({
                  ...params,
                  include_cancelled: e.target.checked ? "false" : "",
                  page: "",
                })
              }
              className="accent-brand"
            />
            Hide cancelled pairs
          </label>
        </>
      }
      report={report}
      onCsv={exportCsv}
      csvBusy={exporting}
      notice={
        refused.message && refused.key === filtersKey ? (
          <p
            role="alert"
            className="rounded-lg bg-warning-bg px-4 py-3 text-[13px] text-warning-fg print:hidden"
          >
            {refused.message}
          </p>
        ) : null
      }
    >
      {(data) => (
        <DayBookTable
          book={data}
          onPage={(n) => onChange({ ...params, page: n > 1 ? String(n) : "" })}
        />
      )}
    </ReportShell>
  );
}

const ROLE_STYLE: Record<DayBookRole, string> = {
  cancelled: "bg-danger-bg text-danger-fg",
  cancel_contra: "bg-warning-bg text-warning-fg",
  reversal: "bg-info-bg text-info-fg",
  // only a reversed original shows a pill
  normal: "bg-warning-bg text-warning-fg",
};

function RolePill({ voucher }: { voucher: DayBookVoucher }) {
  const label = roleLabel(voucher);
  if (!label) return null;
  return <span className={cn(PILL, ROLE_STYLE[voucher.role])}>{label}</span>;
}

function DayBookTable({
  book,
  onPage,
}: {
  book: DayBook;
  onPage: (page: number) => void;
}) {
  if (book.count === 0)
    return (
      <EmptyPanel icon={BookOpen} title="No posted vouchers match this filter." />
    );
  const pages = Math.ceil(book.count / book.page_size);
  if (book.vouchers.length === 0)
    return (
      <EmptyPanel
        icon={BookOpen}
        title="No vouchers on this page"
        action={
          <Button variant="outline" size="sm" onClick={() => onPage(1)}>
            First page
          </Button>
        }
      />
    );

  const first = (book.page - 1) * book.page_size + 1;
  const shown = `Showing ${first}–${first + book.vouchers.length - 1} of ${voucherCount(book.count)}`;
  const td = "px-4 py-2.5";
  return (
    <>
      <div className="overflow-x-auto">
        <table className="w-full text-[13.5px]" aria-label="Day book">
          <thead>
            <tr className={THEAD_ROW}>
              <th className={TH}>Date</th>
              <th className={TH}>Voucher</th>
              <th className={TH}>Type</th>
              <th className={TH}>Invoice no.</th>
              <th className={TH}>Party / narration</th>
              <th className={TH}>Status</th>
              <th className={cn(TH, "text-right")}>Amount</th>
            </tr>
          </thead>
          <tbody>
            {book.vouchers.map((v) => (
              <tr
                key={v.id}
                data-row="voucher"
                className={cn(
                  "border-b border-line-soft",
                  (v.role === "cancelled" || v.role === "cancel_contra") &&
                    "text-muted"
                )}
              >
                <td className={cn(td, "whitespace-nowrap text-muted")}>
                  {show(v.date)}
                </td>
                <td className={cn(td, "whitespace-nowrap")}>
                  <Link
                    href={`/books/vouchers/${v.id}`}
                    className="font-mono text-[12.5px] font-medium text-fg hover:text-brand"
                  >
                    {v.number ?? "—"}
                  </Link>
                </td>
                <td className={cn(td, "whitespace-nowrap")}>{v.type_name}</td>
                <td className={cn(td, "whitespace-nowrap")}>
                  {listInvoiceNo(v) ?? <span className="text-muted">—</span>}
                </td>
                <td className={cn(td, "max-w-[44ch]")}>
                  {partyLabel(v) || (v.narration ? null : "—")}
                  {v.narration && (
                    <span className="block text-[12.5px] text-muted">
                      {v.narration}
                    </span>
                  )}
                </td>
                <td className={td}>
                  <RolePill voucher={v} />
                </td>
                <td className={cn(td, "tabular whitespace-nowrap text-right")}>
                  {money(v.amount).formatted}
                </td>
              </tr>
            ))}
          </tbody>
          {/* a row group, not <tfoot>: print must not repeat the total per sheet */}
          <tbody>
            <tr data-row="total" className="border-t-2 border-border font-semibold">
              <td className={td} colSpan={6}>
                Total ({voucherCount(book.count)})
              </td>
              <td className={cn(td, "tabular whitespace-nowrap text-right")}>
                {money(book.total).formatted}
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      {pages > 1 && (
        <>
          <nav
            aria-label="Pages"
            className="flex flex-wrap items-center justify-between gap-2 border-t border-border px-4 py-3 text-[13px] text-muted print:hidden"
          >
            <span>{shown}</span>
            <span className="flex items-center gap-2">
              <Button
                variant="outline"
                size="sm"
                disabled={book.page <= 1}
                onClick={() => onPage(book.page - 1)}
              >
                Previous
              </Button>
              Page {book.page} of {pages}
              <Button
                variant="outline"
                size="sm"
                disabled={book.page >= pages}
                onClick={() => onPage(book.page + 1)}
              >
                Next
              </Button>
            </span>
          </nav>
          {/* a printed page must not pass for the whole day book */}
          <p className="hidden px-4 py-2 text-[12px] print:block">
            {shown} (page {book.page} of {pages}). The total covers all of them.
          </p>
        </>
      )}
    </>
  );
}
