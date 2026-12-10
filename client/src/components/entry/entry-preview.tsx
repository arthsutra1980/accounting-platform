import { Loader2, OctagonAlert, TriangleAlert } from "lucide-react";

import { Amount } from "@/components/books/amount";
import { BalancedBadge } from "@/components/books/pills";
import { GstLinesTable } from "@/components/books/gst-lines";
import type {
  BalanceCheck,
  EntryGst,
  EntryPreview,
  EntryPreviewItem,
  StockCheck,
} from "@/lib/api/types";
import { money } from "@/lib/money";
import { formatGstRate, formatQty, formatRate } from "@/lib/stock";
import type { PreviewOutcome } from "@/lib/entry";
import { formatDisplayDate } from "@/lib/utils";

/**
 * The server-composed Dr/Cr lines (C4), rendered as-is: no line, side, total or
 * tax figure is computed here (ADR-0027).
 */
export function EntryPreviewTable({ preview }: { preview: EntryPreview }) {
  return (
    <div className="space-y-3">
      <p className="text-[12.5px] text-muted">
        Will post as <b className="text-fg">{preview.voucher_type_name}</b> ·{" "}
        {formatDisplayDate(preview.date) || preview.date} · number assigned on
        posting
      </p>
      <PreviewItems items={preview.items ?? []} split={preview.tax?.split} />
      <div className="overflow-x-auto rounded-lg border border-border">
        <table className="w-full text-[13px]">
          <thead>
            <tr className="border-b border-border text-left text-[11.5px] uppercase tracking-wide text-muted-2">
              <th className="px-3 py-2 font-semibold">Ledger</th>
              <th className="px-3 py-2 text-right font-semibold">Debit</th>
              <th className="px-3 py-2 text-right font-semibold">Credit</th>
            </tr>
          </thead>
          <tbody>
            {preview.lines.map((line, i) => (
              <tr
                key={`${line.role}-${line.ledger_id ?? line.ledger_name}-${i}`}
                className="border-b border-line-soft last:border-0"
              >
                <td className="px-3 py-2">
                  {line.ledger_name}
                  {line.will_create && (
                    <span className="ml-1.5 text-[11.5px] text-muted">
                      (new ledger)
                    </span>
                  )}
                </td>
                <td className="px-3 py-2 text-right">
                  <Amount value={line.debit} side="dr" />
                </td>
                <td className="px-3 py-2 text-right">
                  <Amount value={line.credit} side="cr" />
                </td>
              </tr>
            ))}
          </tbody>
          <tfoot>
            <tr className="border-t border-border bg-surface-muted font-semibold">
              <td className="px-3 py-2">
                <BalancedBadge balanced={preview.balanced} />
              </td>
              <td className="px-3 py-2 text-right">
                <Amount value={preview.total_debit} />
              </td>
              <td className="px-3 py-2 text-right">
                <Amount value={preview.total_credit} />
              </td>
            </tr>
          </tfoot>
        </table>
      </div>
      {preview.note && (
        <p className="text-[12.5px] text-muted">{preview.note}</p>
      )}
      <ReverseChargeNote preview={preview} />
      <CessTotal preview={preview} />
      <GstBreakdown gst={preview.gst} />
      <GstWarnings warnings={preview.gst_warnings ?? []} />
      <BalanceChecks checks={preview.balance_checks ?? []} />
      <StockChecks checks={preview.stock_checks ?? []} />
    </div>
  );
}

/**
 * Plan 0018 E-C3: under reverse charge the supplier is owed the taxable value
 * only (`invoice_total`, as sent); the tax sits on the (RCM) heads above.
 */
export function ReverseChargeNote({ preview }: { preview: EntryPreview }) {
  if (!preview.tax?.reverse_charge) return null;
  return (
    <p
      data-rcm-note
      className="rounded-lg border border-border bg-brand-tint px-3 py-2 text-[12.5px] text-fg"
    >
      <b>Reverse charge.</b> The supplier is owed{" "}
      <b className="tabular">{money(preview.tax.invoice_total).formatted}</b>{" "}
      (taxable value only). The GST is booked on the Input (RCM) and Output
      (RCM) ledgers: you pay it in cash in GSTR-3B and claim it back as ITC.
    </p>
  );
}

/** Plan 0018 E-C3 `tax.cess`: shown when the entry carries cess (as sent). */
export function CessTotal({ preview }: { preview: EntryPreview }) {
  const cess = preview.tax?.cess;
  if (!cess || money(cess).isZero) return null;
  return (
    <p data-tax-cess className="text-[12.5px] text-muted">
      Cess <b className="tabular text-fg">{money(cess).formatted}</b> · Invoice
      total{" "}
      <b className="tabular text-fg">
        {money(preview.tax!.invoice_total).formatted}
      </b>
    </p>
  );
}

/** S5 `items`: the server's per-line taxable value and tax, as sent. */
function PreviewItems({
  items,
  split,
}: {
  items: EntryPreviewItem[];
  split: "cgst_sgst" | "igst" | undefined;
}) {
  if (items.length === 0) return null;
  const igst = split === "igst";
  return (
    <div className="overflow-x-auto rounded-lg border border-border">
      <table className="w-full text-[12.5px]" aria-label="Preview items">
        <thead>
          <tr className="border-b border-border text-left text-[11px] uppercase tracking-wide text-muted-2">
            <th className="px-3 py-1.5 font-semibold">Item</th>
            <th className="px-3 py-1.5 text-right font-semibold">Qty</th>
            <th className="px-3 py-1.5 text-right font-semibold">Rate</th>
            <th className="px-3 py-1.5 text-right font-semibold">Taxable</th>
            <th className="px-3 py-1.5 text-right font-semibold">GST</th>
            <th className="px-3 py-1.5 text-right font-semibold">
              {igst ? "IGST" : "CGST + SGST"}
            </th>
          </tr>
        </thead>
        <tbody>
          {items.map((it) => (
            <tr key={it.line_no} className="border-b border-line-soft last:border-0">
              <td className="px-3 py-1.5">{it.name}</td>
              <td className="px-3 py-1.5 text-right tabular whitespace-nowrap">
                {formatQty(it.qty)} {it.unit}
              </td>
              <td className="px-3 py-1.5 text-right tabular">{formatRate(it.rate)}</td>
              <td className="px-3 py-1.5 text-right tabular">
                {money(it.taxable_value).formatted}
              </td>
              <td className="px-3 py-1.5 text-right">{formatGstRate(it.gst_rate)}</td>
              <td className="px-3 py-1.5 text-right tabular whitespace-nowrap">
                {igst
                  ? money(it.igst).formatted
                  : `${money(it.cgst).formatted} + ${money(it.sgst).formatted}`}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** Plan 0018 A-C1 `gst`: place of supply, party GSTIN and per-rate/HSN lines, as sent. */
export function GstBreakdown({ gst }: { gst: EntryGst | null | undefined }) {
  if (!gst) return null;
  return (
    <div data-gst-breakdown className="space-y-1.5">
      <p className="text-[12.5px] text-muted">
        Place of supply:{" "}
        <b className="text-fg">
          {gst.place_of_supply_name ?? gst.place_of_supply ?? "—"}
        </b>
        {gst.place_of_supply_name && gst.place_of_supply
          ? ` (${gst.place_of_supply})`
          : ""}
        {" · "}Party GSTIN:{" "}
        <b className="tabular text-fg">{gst.party_gstin ?? "Unregistered"}</b>
      </p>
      <GstLinesTable lines={gst.lines} label="Preview GST" />
    </div>
  );
}

/** Plan 0018 `gst_warnings`: informing notes (e.g. invoice no. needed to post). */
export function GstWarnings({ warnings }: { warnings: string[] }) {
  if (warnings.length === 0) return null;
  return (
    <ul className="space-y-1.5">
      {warnings.map((w) => (
        <li key={w} data-gst-warning>
          <p className="flex gap-2 rounded-lg bg-warning-bg px-3 py-2 text-[13px] text-warning-fg">
            <TriangleAlert className="mt-0.5 size-4 shrink-0" />
            <span>{w}</span>
          </p>
        </li>
      ))}
    </ul>
  );
}

/** S5 `stock_checks`: amber notes for `warn` — never blocking. */
export function StockChecks({ checks }: { checks: StockCheck[] }) {
  const warns = checks.filter((c) => c.status === "warn");
  if (warns.length === 0) return null;
  return (
    <ul className="space-y-1.5">
      {warns.map((c) => (
        <li key={c.stock_item_id} data-stock-check={c.status}>
          <p className="flex gap-2 rounded-lg bg-warning-bg px-3 py-2 text-[13px] text-warning-fg">
            <TriangleAlert className="mt-0.5 size-4 shrink-0" />
            <span>
              {c.message} You can still post; the stock page will show it
              below zero.
            </span>
          </p>
        </li>
      ))}
    </ul>
  );
}

/**
 * K9: the server's cash/bank projection, as it says it. `block` (cash below
 * zero) also disables Save & post; `warn` (bank overdraft) only informs.
 */
export function BalanceChecks({ checks }: { checks: BalanceCheck[] }) {
  if (checks.length === 0) return null;
  return (
    <ul className="space-y-1.5">
      {checks.map((c) => (
        <li key={c.ledger_id} data-balance-check={c.status}>
          {c.status === "ok" ? (
            <p className="text-[12.5px] text-muted">
              {c.ledger_name} after this:{" "}
              <span className="tabular text-fg">
                {money(c.balance_after).formatted}
              </span>
            </p>
          ) : (
            <p
              role={c.status === "block" ? "alert" : undefined}
              className={
                c.status === "block"
                  ? "flex gap-2 rounded-lg bg-danger-bg px-3 py-2 text-[13px] text-danger-fg"
                  : "flex gap-2 rounded-lg bg-warning-bg px-3 py-2 text-[13px] text-warning-fg"
              }
            >
              {c.status === "block" ? (
                <OctagonAlert className="mt-0.5 size-4 shrink-0" />
              ) : (
                <TriangleAlert className="mt-0.5 size-4 shrink-0" />
              )}
              <span>{c.message}</span>
            </p>
          )}
        </li>
      ))}
    </ul>
  );
}

/** Some cash ledger would go below zero: the entry may be saved, not posted. */
export const postBlocked = (preview: EntryPreview | undefined) =>
  !!preview?.balance_checks?.some((c) => c.status === "block");

/** The right-hand "Entry preview" panel for whatever state the intent is in. */
export function EntryPreviewPanel({
  outcome,
  incomplete,
  loading,
}: {
  outcome: PreviewOutcome | undefined;
  incomplete: boolean;
  loading: boolean;
}) {
  if (incomplete)
    return (
      <p className="py-6 text-center text-[13px] text-muted">
        Fill in the entry and the engine will show its balanced Dr/Cr lines
        here.
      </p>
    );
  if (outcome?.kind === "preview")
    return <EntryPreviewTable preview={outcome.preview} />;
  if (outcome?.kind === "refused")
    return (
      <p className="py-6 text-center text-[13px] text-muted">
        No preview — fix the entry first.
      </p>
    );
  return (
    <p className="flex items-center justify-center gap-2 py-6 text-[13px] text-muted">
      {loading && <Loader2 className="size-4 animate-spin" />}
      Building the preview…
    </p>
  );
}
