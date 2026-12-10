"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { BookOpen } from "lucide-react";

import { Amount } from "@/components/books/amount";
import {
  BooksHeader,
  Card,
  EmptyPanel,
  ErrorPanel,
  NoCompany,
  TableSkeleton,
} from "@/components/books/page-parts";
import {
  IncompleteGstBadge,
  ReverseChargeBadge,
} from "@/components/books/voucher-invoice";
import { VoucherStatusPill } from "@/components/books/pills";
import { SearchBox } from "@/components/masters/parts";
import { buttonClasses } from "@/components/ui/button";
import type { VoucherStatus } from "@/lib/api";
import { useAuth } from "@/lib/auth/auth-context";
import { useCan } from "@/lib/auth/use-can";
import {
  ledgerMap,
  listInvoiceNo,
  partyName,
  voucherTotals,
} from "@/lib/books";
import { useLedgers, useVouchers, useVoucherTypes } from "@/lib/books-queries";
import { cn, formatDisplayDate } from "@/lib/utils";

const FILTERS: { label: string; value?: VoucherStatus }[] = [
  { label: "All" },
  { label: "Draft", value: "draft" },
  { label: "Posted", value: "posted" },
  { label: "Cancelled", value: "cancelled" },
];

export default function VouchersPage() {
  const router = useRouter();
  const { activeCompany } = useAuth();
  const canWrite = useCan("vouchers:write");
  const [status, setStatus] = useState<VoucherStatus | undefined>();
  const [search, setSearch] = useState("");
  const [invoiceNo, setInvoiceNo] = useState("");
  // the server filters (normalised contains-match); ask once typing pauses
  useEffect(() => {
    const t = setTimeout(() => setInvoiceNo(search.trim()), 300);
    return () => clearTimeout(t);
  }, [search]);
  const vouchers = useVouchers(status, invoiceNo);
  const ledgers = useLedgers();
  const types = useVoucherTypes();

  const byId = ledgerMap(ledgers.data ?? []);
  const typeName = new Map(types.data?.map((t) => [t.id, t.name]));
  const rows = [...(vouchers.data ?? [])].sort(
    (a, b) =>
      b.date.localeCompare(a.date) ||
      (b.number ?? "").localeCompare(a.number ?? "")
  );

  let body: React.ReactNode;
  if (!activeCompany) body = <NoCompany />;
  else if (vouchers.isError)
    body = <ErrorPanel what="vouchers" onRetry={() => vouchers.refetch()} />;
  else if (vouchers.isLoading) body = <TableSkeleton />;
  else if (rows.length === 0)
    body = (
      <EmptyPanel
        icon={BookOpen}
        title={
          invoiceNo
            ? `No vouchers match invoice no. “${invoiceNo}”`
            : status
              ? `No ${status} vouchers`
              : "No vouchers yet"
        }
        action={
          <div className="flex flex-wrap justify-center gap-2">
            {canWrite && (
              <Link
                href="/books/new-entry"
                className={buttonClasses("primary", "sm")}
              >
                ＋ New entry
              </Link>
            )}
            <Link href="/invoices" className={buttonClasses("outline", "sm")}>
              Go to the document inbox
            </Link>
          </div>
        }
      >
        Record one with New entry, or use “Post to books” on a saved document
        to create a draft voucher.
      </EmptyPanel>
    );
  else
    body = (
      <div className="overflow-x-auto">
        <table className="w-full text-[13.5px]">
          <thead>
            <tr className="border-b border-border text-left text-[12px] uppercase tracking-wide text-muted-2">
              <th className="px-4 py-3 font-semibold">Number</th>
              <th className="px-4 py-3 font-semibold">Date</th>
              <th className="px-4 py-3 font-semibold">Type</th>
              <th className="px-4 py-3 font-semibold">Invoice no.</th>
              <th className="px-4 py-3 font-semibold">Party / narration</th>
              <th className="px-4 py-3 font-semibold">Status</th>
              <th className="px-4 py-3 text-right font-semibold">Amount</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((v) => {
              const party = partyName(v, byId);
              return (
                <tr
                  key={v.id}
                  onClick={() => router.push(`/books/vouchers/${v.id}`)}
                  className="cursor-pointer border-b border-line-soft last:border-0 hover:bg-surface-muted"
                >
                  <td className="whitespace-nowrap px-4 py-3">
                    <Link
                      href={`/books/vouchers/${v.id}`}
                      onClick={(e) => e.stopPropagation()}
                      className="font-medium text-fg hover:text-brand"
                    >
                      {v.number ?? <span className="text-muted">Draft</span>}
                    </Link>
                  </td>
                  <td className="whitespace-nowrap px-4 py-3 text-muted">
                    {formatDisplayDate(v.date) || v.date}
                  </td>
                  <td className="px-4 py-3 text-muted">
                    {typeName.get(v.voucher_type_id) ?? "—"}
                  </td>
                  <td className="whitespace-nowrap px-4 py-3">
                    {listInvoiceNo(v) ?? <span className="text-muted">—</span>}
                  </td>
                  <td className="px-4 py-3">
                    {party && <div className="text-fg">{party}</div>}
                    <div className="max-w-[40ch] truncate text-[12px] text-muted">
                      {v.narration ?? (party ? "" : "—")}
                    </div>
                  </td>
                  <td className="px-4 py-3">
                    <VoucherStatusPill voucher={v} />
                    {v.gst_detail_status === "incomplete" && (
                      <div className="mt-1">
                        <IncompleteGstBadge status={v.gst_detail_status} />
                      </div>
                    )}
                    {v.reverse_charge && (
                      <div className="mt-1">
                        <ReverseChargeBadge on />
                      </div>
                    )}
                  </td>
                  <td className="px-4 py-3 text-right font-medium">
                    <Amount value={voucherTotals(v).debit} />
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    );

  return (
    <div className="space-y-6">
      <BooksHeader title="Vouchers">
        Double-entry vouchers for{" "}
        <b className="text-fg">{activeCompany?.name ?? "this company"}</b>.
        Drafts affect nothing until posted.
      </BooksHeader>
      <div className="flex flex-wrap gap-1.5" role="group" aria-label="Status">
        {FILTERS.map((f) => (
          <button
            key={f.label}
            onClick={() => setStatus(f.value)}
            aria-pressed={status === f.value}
            className={cn(
              "rounded-full border px-3 py-1 text-[13px] font-medium transition-colors",
              status === f.value
                ? "border-brand bg-brand-subtle text-brand-subtle-fg"
                : "border-border bg-surface text-muted hover:text-fg"
            )}
          >
            {f.label}
          </button>
        ))}
      </div>
      <SearchBox
        value={search}
        onChange={setSearch}
        maxLength={64}
        placeholder="Search by invoice no…"
        label="Search by invoice no."
      />
      <Card>{body}</Card>
    </div>
  );
}
