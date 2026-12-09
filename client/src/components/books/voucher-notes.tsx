"use client";

import Link from "next/link";

import { buttonClasses } from "@/components/ui/button";
import type { Voucher } from "@/lib/api/types";
import { useCan } from "@/lib/auth/use-can";
import { hasBalance, noteTypeLabel, REASON_LABEL } from "@/lib/entry-note";
import { money } from "@/lib/money";
import { placeOfSupplyLabel } from "@/lib/states";
import { formatDisplayDate } from "@/lib/utils";

import { GstLinesTable } from "./gst-lines";
import { NoteBalanceView } from "./note-balance";
import { VoucherStatusPill } from "./pills";

const dash = <span className="text-muted">—</span>;

/** The voucher type code → what a note against it is called. */
const NOTE_FOR: Record<string, { type: "credit_note" | "debit_note"; label: string; verb: "creditable" | "debitable" }> = {
  SALES: { type: "credit_note", label: "Issue credit note", verb: "creditable" },
  PURCHASE: { type: "debit_note", label: "Issue debit note", verb: "debitable" },
};

export const isNoteCode = (code: string | undefined) =>
  code === "CREDIT_NOTE" || code === "DEBIT_NOTE";

/**
 * Plan 0018 B4. On a posted Sales/Purchase: its live notes, what is still left
 * to credit/debit, and the "Issue credit/debit note" action (opens New entry
 * linked to this invoice). On a credit/debit note: what it is against and why.
 */
export function VoucherNotes({
  voucher,
  typeCode,
}: {
  voucher: Voucher;
  typeCode: string | undefined;
}) {
  const canWrite = useCan("vouchers:write");
  if (isNoteCode(typeCode)) return <NoteDetails voucher={voucher} typeCode={typeCode!} />;
  const issue = typeCode ? NOTE_FOR[typeCode] : undefined;
  if (!issue || voucher.status !== "posted") return null;

  const notes = voucher.notes ?? [];
  const balance = voucher.note_balance;
  const canIssue = canWrite && !!balance && hasBalance(balance);
  return (
    <section className="space-y-2" aria-label="Credit and debit notes">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="font-display text-[16px] font-semibold">
          {issue.type === "credit_note" ? "Credit notes" : "Debit notes"}
        </h2>
        {canIssue && (
          <Link
            data-issue-note
            href={`/books/new-entry?note=${issue.type}&against=${voucher.id}`}
            className={buttonClasses("outline", "sm")}
          >
            {issue.label}
          </Link>
        )}
      </div>
      <div className="space-y-3 rounded-[var(--radius)] border border-border bg-surface p-4">
        {notes.length === 0 ? (
          <p className="text-[12.5px] text-muted">None issued against this invoice.</p>
        ) : (
          <div className="overflow-x-auto rounded-lg border border-border">
            <table className="w-full text-[12.5px]" aria-label="Notes against this invoice">
              <thead>
                <tr className="border-b border-border text-left text-[11px] uppercase tracking-wide text-muted-2">
                  <th className="px-3 py-1.5 font-semibold">Number</th>
                  <th className="px-3 py-1.5 font-semibold">Type</th>
                  <th className="px-3 py-1.5 font-semibold">Date</th>
                  <th className="px-3 py-1.5 font-semibold">Status</th>
                  <th className="px-3 py-1.5 text-right font-semibold">Taxable</th>
                  <th className="px-3 py-1.5 text-right font-semibold">Tax</th>
                </tr>
              </thead>
              <tbody>
                {notes.map((n) => (
                  <tr key={n.id} data-note-row className="border-b border-line-soft last:border-0">
                    <td className="px-3 py-1.5">
                      <Link
                        href={`/books/vouchers/${n.id}`}
                        className="font-medium text-brand hover:underline"
                      >
                        {n.number ?? "Draft"}
                      </Link>
                    </td>
                    <td className="px-3 py-1.5">{noteTypeLabel(n.type)}</td>
                    <td className="px-3 py-1.5">{formatDisplayDate(n.date) || n.date}</td>
                    <td className="px-3 py-1.5">
                      <VoucherStatusPill voucher={{ status: n.status, reversal_voucher_id: null }} />
                    </td>
                    <td className="px-3 py-1.5 text-right tabular">{money(n.taxable).formatted}</td>
                    <td className="px-3 py-1.5 text-right tabular">{money(n.tax).formatted}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {balance && <NoteBalanceView balance={balance} verb={issue.verb} />}
      </div>
    </section>
  );
}

/** A credit/debit note: the invoice it is against, the reason and its GST. */
function NoteDetails({ voucher, typeCode }: { voucher: Voucher; typeCode: string }) {
  const debit = typeCode === "DEBIT_NOTE";
  const row = (label: string, value: React.ReactNode) => (
    <div className="min-w-0">
      <dt className="text-[11.5px] font-medium uppercase tracking-wide text-muted-2">{label}</dt>
      <dd className="mt-0.5 break-words text-[13.5px] text-fg">{value}</dd>
    </div>
  );
  const date = (d: string | null | undefined) =>
    d ? formatDisplayDate(d) || d : dash;
  const lines = voucher.gst_lines ?? [];
  return (
    <section className="space-y-2" aria-label="Note details">
      <h2 className="font-display text-[16px] font-semibold">
        {debit ? "Debit note" : "Credit note"} details
      </h2>
      <div className="space-y-4 rounded-[var(--radius)] border border-border bg-surface p-4">
        <dl className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          {row(
            "Against",
            voucher.against_voucher_id ? (
              <Link
                data-against-link
                href={`/books/vouchers/${voucher.against_voucher_id}`}
                className="font-medium text-brand hover:underline"
              >
                Against {voucher.against_voucher_number ?? "original invoice"}
              </Link>
            ) : (
              dash
            )
          )}
          {row("Original invoice no.", voucher.original_invoice_no ?? dash)}
          {row("Original invoice date", date(voucher.original_invoice_date))}
          {row("Reason", voucher.note_reason ? REASON_LABEL[voucher.note_reason] : dash)}
          {debit && row("Supplier's credit note no.", voucher.party_invoice_no ?? dash)}
          {debit && row("Supplier's credit note date", date(voucher.party_invoice_date))}
          {row(
            "Place of supply",
            voucher.place_of_supply ? placeOfSupplyLabel(voucher.place_of_supply) : dash
          )}
          {row("Party GSTIN", voucher.party_gstin ?? "Unregistered")}
        </dl>
        {lines.length > 0 && <GstLinesTable lines={lines} label="GST lines" />}
      </div>
    </section>
  );
}
