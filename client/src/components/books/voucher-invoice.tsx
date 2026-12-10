"use client";

import { Loader2, Pencil, TriangleAlert } from "lucide-react";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import { FIELD, Field } from "@/components/entry/fields";
import type { Voucher, VoucherInvoiceEdit } from "@/lib/api/types";
import { useCan } from "@/lib/auth/use-can";
import { useUpdateVoucherInvoice } from "@/lib/books-queries";
import { MAX_INVOICE_NO } from "@/lib/entry";
import { placeOfSupplyLabel } from "@/lib/states";
import { formatDisplayDate } from "@/lib/utils";

import { GstLinesTable } from "./gst-lines";

export type GstKind = "sales" | "purchase";

/** The GST kind of a voucher type code, or null for non-GST vouchers. */
export const gstKind = (typeCode: string | undefined): GstKind | null =>
  typeCode === "SALES" ? "sales" : typeCode === "PURCHASE" ? "purchase" : null;

/** Plan 0018: "Incomplete GST details" — shown on the detail and the lists. */
export function IncompleteGstBadge({
  status,
}: {
  status: Voucher["gst_detail_status"];
}) {
  if (status !== "incomplete") return null;
  return (
    <span
      data-gst-incomplete
      title="This voucher is missing GST details that returns need (supplier invoice, place of supply or tax lines)."
      className="inline-flex items-center gap-1 whitespace-nowrap rounded-full bg-warning-bg px-2.5 py-0.5 text-xs font-medium text-warning-fg"
    >
      <TriangleAlert className="size-3.5" /> Incomplete GST details
    </span>
  );
}

/** Plan 0018 E-C5: a purchase / debit note under reverse charge. */
export function ReverseChargeBadge({ on }: { on: boolean | undefined }) {
  if (!on) return null;
  return (
    <span
      data-rcm
      title="Reverse charge: the GST on this purchase is paid by us, in cash, and claimed back as ITC."
      className="inline-flex items-center whitespace-nowrap rounded-full bg-brand-subtle px-2.5 py-0.5 text-xs font-medium text-brand-subtle-fg"
    >
      Reverse charge
    </span>
  );
}

/**
 * Plan 0018 A6: a sales/purchase voucher's GST identity (invoice no./date,
 * place of supply, party GSTIN) and its per-rate/HSN lines. A draft's invoice
 * fields are editable through `PUT /vouchers/{id}` — this is where the inbox
 * reviewer corrects what the OCR filled in.
 */
export function VoucherInvoice({
  voucher,
  typeCode,
}: {
  voucher: Voucher;
  typeCode: string | undefined;
}) {
  const kind = gstKind(typeCode);
  const canWrite = useCan("vouchers:write");
  const [editing, setEditing] = useState(false);
  if (!kind) return null;

  const purchase = kind === "purchase";
  const editable = voucher.status === "draft" && canWrite;
  const lines = voucher.gst_lines ?? [];
  const row = (label: string, value: React.ReactNode) => (
    <div className="min-w-0">
      <dt className="text-[11.5px] font-medium uppercase tracking-wide text-muted-2">
        {label}
      </dt>
      <dd className="mt-0.5 break-words text-[13.5px] text-fg">{value}</dd>
    </div>
  );
  const dash = <span className="text-muted">—</span>;

  return (
    <section className="space-y-2" aria-label="Invoice details">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="flex flex-wrap items-center gap-2 font-display text-[16px] font-semibold">
          Invoice &amp; GST details
          <IncompleteGstBadge status={voucher.gst_detail_status} />
        </h2>
        {editable && !editing && (
          <Button variant="outline" size="sm" onClick={() => setEditing(true)}>
            <Pencil className="size-3.5" /> Edit invoice details
          </Button>
        )}
      </div>
      <div className="space-y-4 rounded-[var(--radius)] border border-border bg-surface p-4">
        {editing ? (
          <InvoiceEditForm
            voucher={voucher}
            purchase={purchase}
            onDone={() => setEditing(false)}
          />
        ) : (
          <dl className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            {purchase
              ? row("Supplier invoice no.", voucher.party_invoice_no ?? dash)
              : row("External invoice no.", voucher.external_invoice_no ?? dash)}
            {purchase &&
              row(
                "Invoice date",
                voucher.party_invoice_date
                  ? formatDisplayDate(voucher.party_invoice_date) ||
                      voucher.party_invoice_date
                  : dash
              )}
            {row(
              "Place of supply",
              voucher.place_of_supply
                ? placeOfSupplyLabel(voucher.place_of_supply)
                : dash
            )}
            {row("Party GSTIN", voucher.party_gstin ?? "Unregistered")}
            {purchase &&
              row("Reverse charge", voucher.reverse_charge ? "Yes" : "No")}
          </dl>
        )}
        {lines.length > 0 ? (
          <GstLinesTable lines={lines} label="GST lines" />
        ) : (
          <p className="text-[12.5px] text-muted">
            No GST lines yet
            {voucher.status === "draft" ? " — they are derived when posted." : "."}
          </p>
        )}
      </div>
    </section>
  );
}

function InvoiceEditForm({
  voucher,
  purchase,
  onDone,
}: {
  voucher: Voucher;
  purchase: boolean;
  onDone: () => void;
}) {
  const update = useUpdateVoucherInvoice();
  const [no, setNo] = useState(
    (purchase ? voucher.party_invoice_no : voucher.external_invoice_no) ?? ""
  );
  const [date, setDate] = useState(voucher.party_invoice_date ?? "");
  const [refusal, setRefusal] = useState<string | null>(null);

  function save(e: React.FormEvent) {
    e.preventDefault();
    setRefusal(null);
    // only what changed is sent; "" clears (A-C2)
    const patch: VoucherInvoiceEdit = {};
    if (purchase) {
      if (no.trim() !== (voucher.party_invoice_no ?? ""))
        patch.party_invoice_no = no.trim();
      if (date !== (voucher.party_invoice_date ?? ""))
        patch.party_invoice_date = date;
    } else if (no.trim() !== (voucher.external_invoice_no ?? "")) {
      patch.external_invoice_no = no.trim();
    }
    if (Object.keys(patch).length === 0) return onDone();
    update.mutate(
      { id: voucher.id, patch },
      {
        onSuccess: (outcome) =>
          outcome.kind === "done" ? onDone() : setRefusal(outcome.message),
      }
    );
  }

  return (
    <form onSubmit={save} className="space-y-3">
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label={purchase ? "Supplier invoice no." : "External invoice no."}>
          <input
            type="text"
            name="invoiceNo"
            value={no}
            maxLength={MAX_INVOICE_NO + 8}
            onChange={(e) => setNo(e.target.value)}
            className={FIELD}
          />
        </Field>
        {purchase && (
          <Field label="Invoice date">
            <input
              type="date"
              name="invoiceDate"
              value={date}
              max={voucher.date}
              onChange={(e) => setDate(e.target.value)}
              className={FIELD}
            />
          </Field>
        )}
      </div>
      {refusal && (
        <p role="alert" className="text-[13px] text-danger-fg">
          {refusal}
        </p>
      )}
      <div className="flex justify-end gap-2">
        <Button
          type="button"
          variant="outline"
          size="sm"
          disabled={update.isPending}
          onClick={onDone}
        >
          Cancel
        </Button>
        <Button type="submit" size="sm" disabled={update.isPending}>
          {update.isPending && <Loader2 className="size-4 animate-spin" />}
          Save details
        </Button>
      </div>
    </form>
  );
}
