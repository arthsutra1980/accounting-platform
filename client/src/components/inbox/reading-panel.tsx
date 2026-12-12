/**
 * What was read off the file: the fields, the masters note and the linked
 * vouchers. Display only. The reading is the reviewed one once saved.
 */
import Link from "next/link";
import { Fragment } from "react";

import { VoucherStatusPill } from "@/components/books/pills";
import type { DocumentVoucher } from "@/lib/api/auth-types";
import type { DocumentInvoice, Invoice } from "@/lib/api/types";
import {
  InvoiceStockNotes,
  LineStockCell,
} from "@/components/inbox/line-stock";
import { ReviewIssues } from "@/components/inbox/review-issues";
import { buildReviewIssues, type EditField } from "@/lib/review-issues";
import { lineStock } from "@/lib/stock-inbox";
import { formatDisplayDate, formatInr } from "@/lib/utils";

type Fact = [label: string, value: React.ReactNode];

const text = (value: string | null | undefined) => value || "—";
const mono = (value: React.ReactNode) => (
  <span className="font-mono">{value}</span>
);

function itemFacts(
  item: DocumentInvoice["items"][number],
  stockCell?: (line: DocumentInvoice["items"][number]) => React.ReactNode
): Fact[] {
  const stock = stockCell && lineStock(item) ? stockCell(item) : null;
  return [
    ["Item", text(item.description)],
    ["HSN / SAC", mono(text(item.hsn_sac))],
    [
      "Qty",
      item.quantity === null
        ? "—"
        : `${item.quantity} ${item.unit ?? ""}`.trim(),
    ],
    ["Rate", formatInr(item.rate)],
    ...(stock ? ([["Stock", stock]] as Fact[]) : []),
  ];
}

function invoiceFacts(
  inv: DocumentInvoice,
  documentId?: string
): Fact[] {
  return [
    ["Party", text(inv.party_name)],
    ["GSTIN", mono(text(inv.party_gstin))],
    ["Invoice no", mono(text(inv.invoice_number))],
    [
      "Date",
      formatDisplayDate(inv.invoice_date ?? "") || text(inv.invoice_date),
    ],
    ...(inv.items.length > 0
      ? inv.items.flatMap((item, n) =>
          itemFacts(
            item,
            documentId
              ? (line) => (
                  <LineStockCell
                    documentId={documentId}
                    invoice={inv}
                    line={line}
                    lineIndex={n}
                  />
                )
              : undefined
          )
        )
      : ([["Item", "—"]] as Fact[])),
    ["Taxable", formatInr(inv.taxable_total)],
    ["CGST", formatInr(inv.cgst)],
    ["SGST", formatInr(inv.sgst)],
    ["IGST", formatInr(inv.igst)],
    ["Total", formatInr(inv.invoice_total)],
  ];
}

const plural = (n: number, word: string) => `${n} ${word}${n === 1 ? "" : "s"}`;

/** What a checklist action can do here; a missing handler hides its button. */
export interface IssueActions {
  /** open the OCR editor on that invoice, at that field */
  onEditField?: (invoiceIndex: number, field: EditField) => void;
  onDiscard?: () => void;
  busy?: boolean;
  companyGstin?: string;
}

/** What the checks flagged on one invoice, above its fields (plan 0019). */
function InvoiceIssues({
  invoice,
  reading,
  onEditField,
  onDiscard,
  busy,
  companyGstin,
}: {
  invoice: DocumentInvoice;
  reading: Invoice | undefined;
} & IssueActions) {
  const issues = buildReviewIssues(reading?.exceptions ?? [], {
    companyGstin,
    matchingCompany: invoice.matching_company,
  });
  return (
    <ReviewIssues
      issues={issues}
      busy={busy}
      onDiscard={onDiscard}
      onEdit={
        onEditField &&
        ((action) =>
          onEditField(
            invoice.invoice_index,
            action.kind === "add-lines" ? "item-0" : action.field
          ))
      }
    />
  );
}

/**
 * `readings` is the stored reading (`extraction.invoices`), indexed like
 * `invoice_index`; it carries each invoice's exceptions.
 *
 * `documentId` turns on the per-line stock chip + actions (plan 0012b); a
 * line without a `stock` block (older payload, stock off) shows nothing.
 */
export function ExtractedFields({
  invoices,
  documentId,
  readings,
  issueActions,
}: {
  invoices: DocumentInvoice[];
  documentId?: string;
  readings?: Invoice[];
  issueActions?: IssueActions;
}) {
  return invoices.map((inv, n) => (
    <Fragment key={inv.invoice_index}>
      {invoices.length > 1 && (
        <h4 className="mb-1.5 mt-4 border-t border-border pt-3 text-[13px] font-semibold">
          Invoice {n + 1} of {invoices.length}
        </h4>
      )}
      <InvoiceIssues
        invoice={inv}
        reading={readings?.[inv.invoice_index]}
        {...issueActions}
      />
      {documentId && <InvoiceStockNotes invoice={inv} />}
      <dl className="grid grid-cols-[max-content_minmax(0,1fr)] gap-x-4 gap-y-1.5 text-[13.5px]">
        {invoiceFacts(inv, documentId).map(([label, value], i) => (
          <div key={i} className="contents">
            <dt className="text-muted">{label}</dt>
            <dd className="break-words">{value}</dd>
          </div>
        ))}
      </dl>
    </Fragment>
  ));
}

function partyLine(inv: DocumentInvoice): React.ReactNode {
  if (inv.party_is_new)
    return (
      <>
        Ledger <b>{inv.party_name}</b> will be created when the draft is made.
        {inv.party_gstin_known &&
          " Its GSTIN is already on a party with another name, so check before approving."}
      </>
    );
  if (!inv.party_name)
    return "No party name was read, so no party ledger will be created.";
  return (
    <>
      Party <b>{inv.party_name}</b> is already known. No new ledger is needed.
    </>
  );
}

/** Shown only for invoices that can create masters (`party_is_new` not null). */
export function MastersNote({ invoices }: { invoices: DocumentInvoice[] }) {
  const booked = invoices.filter((i) => i.party_is_new !== null);
  if (booked.length === 0) return null;
  const creating = booked.some((i) => i.party_is_new);
  // a line with a stock chip is handled there; only unmanaged lines keep the note
  const items = booked
    .flatMap((i) => i.items)
    .filter((i) => i.description && !lineStock(i));
  return (
    <div className="rounded-[10px] border border-brand-subtle bg-brand-tint px-[15px] py-[11px] text-[13px]">
      <p className="mb-0.5 font-mono text-[10.5px] font-semibold uppercase tracking-[0.07em] text-brand">
        {creating ? "Masters to create" : "Masters"}
      </p>
      <ul className="space-y-1">
        {booked.map((inv) => (
          <li key={inv.invoice_index}>{partyLine(inv)}</li>
        ))}
        {items.map((item, i) => (
          <li key={`item-${i}`} className="text-muted">
            Stock item <b>{item.description}</b>
            {item.hsn_sac && ` · HSN ${item.hsn_sac}`}
            {item.quantity !== null &&
              ` · qty ${item.quantity} ${item.unit ?? ""}`.trimEnd()}
            : stock is deferred, so no stock master is created.
          </li>
        ))}
      </ul>
    </div>
  );
}

/**
 * M11 (plan 0011): the bridge matched an existing party (GSTIN first, then
 * name) whose name or GSTIN differs from what the invoice prints. The server
 * decides both flags; the draft was still made, so this only asks for a look.
 */
export function PartyMatchNote({ invoices }: { invoices: DocumentInvoice[] }) {
  const lines = invoices.flatMap((inv) => {
    const m = inv.matched_party;
    if (!m) return [];
    const out: { key: string; node: React.ReactNode }[] = [];
    if (m.name_differs)
      out.push({
        key: `${inv.invoice_index}-name`,
        node: (
          <>
            Matched by GSTIN to <b>{m.name}</b> (invoice says{" "}
            <b>{inv.party_name || "no name"}</b>)
          </>
        ),
      });
    if (m.gstin_differs)
      out.push({
        key: `${inv.invoice_index}-gstin`,
        node: (
          <>
            GSTIN on this invoice differs from <b>{m.name}</b>&apos;s
          </>
        ),
      });
    return out;
  });
  if (lines.length === 0) return null;
  return (
    <div
      data-note="party-match"
      className="rounded-[10px] border border-warning-bg bg-warning-bg/60 px-[15px] py-[11px] text-[13px] text-warning-fg"
    >
      <p className="mb-0.5 font-mono text-[10.5px] font-semibold uppercase tracking-[0.07em]">
        Party match
      </p>
      <ul className="space-y-1">
        {lines.map((l) => (
          <li key={l.key}>{l.node}</li>
        ))}
      </ul>
    </div>
  );
}

export function LinkedVouchers({ vouchers }: { vouchers: DocumentVoucher[] }) {
  if (vouchers.length === 0) return null;
  return (
    <div className="mt-3 border-t border-border pt-3">
      <h4 className="mb-1.5 text-[13px] font-semibold">
        {vouchers.length === 1 ? "Voucher" : "Vouchers"}
      </h4>
      <ul className="space-y-1.5 text-[13.5px]">
        {vouchers.map((v) => (
          <li key={v.id} className="flex flex-wrap items-center gap-2">
            <Link
              href={`/books/vouchers/${v.id}`}
              className="font-mono text-brand underline-offset-2 hover:underline"
            >
              {v.number ?? "Unnumbered voucher"}
            </Link>
            <VoucherStatusPill voucher={v} />
          </li>
        ))}
      </ul>
    </div>
  );
}
