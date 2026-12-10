"use client";

import Link from "next/link";
import { useState } from "react";
import { CircleCheck, TriangleAlert } from "lucide-react";

import { Button } from "@/components/ui/button";
import { TH, THEAD_ROW } from "@/components/masters/parts";
import type { GstException, GstExceptionKind } from "@/lib/api";
import { useGstExceptions } from "@/lib/gst-queries";
import { cn, formatDisplayDate } from "@/lib/utils";

export const EXCEPTION_KIND: Record<GstExceptionKind, string> = {
  no_gst_lines: "No GST detail",
  incomplete_gst_detail: "Incomplete GST detail",
  purchase_without_invoice_no: "Purchase without invoice no.",
  registered_party_without_gstin: "Registered party without GSTIN",
  reversed_later: "Reversed in a later period",
  missing_hsn: "Missing HSN",
  rcm_supplier_forward_charge: "Reverse-charge supplier booked without reverse charge",
};

export const voucherHref = (id: string) => `/books/vouchers/${id}`;

/**
 * The exceptions banner shown on every GST tab (C-C7): how many vouchers need
 * a look, how many are left OUT of the figures (`excluded`) and how many are in
 * them but flagged (`included`), with a link to the list.
 */
export function ExceptionsBanner({ period }: { period: string }) {
  const q = useGstExceptions(period);
  const [open, setOpen] = useState(false);
  if (!period || q.isLoading || q.isError || !q.data) return null;
  const list = q.data;
  const excluded = list.filter((e) => e.treatment === "excluded").length;
  const included = list.length - excluded;

  if (list.length === 0)
    return (
      <p
        data-exceptions="0"
        className="flex items-center gap-2 rounded-lg bg-surface-muted px-4 py-2.5 text-[13px] text-muted print:hidden"
      >
        <CircleCheck className="size-4" /> No exceptions in this period.
      </p>
    );

  return (
    <div
      data-exceptions={list.length}
      className="rounded-lg border border-border bg-warning-bg px-4 py-3 text-[13px] text-warning-fg print:hidden"
    >
      <div className="flex flex-wrap items-center gap-2">
        <TriangleAlert className="size-4 shrink-0" />
        <span>
          <b>
            {list.length} {list.length === 1 ? "exception" : "exceptions"}
          </b>{" "}
          in this period:{" "}
          <b data-excluded>{excluded} excluded</b> from the figures,{" "}
          <b data-included>{included} included</b> but flagged.
        </span>
        <Button
          variant="outline"
          size="sm"
          className="ml-auto"
          aria-expanded={open}
          onClick={() => setOpen((o) => !o)}
        >
          {open ? "Hide list" : "View list"}
        </Button>
      </div>
      {open && <ExceptionList items={list} />}
    </div>
  );
}

function ExceptionList({ items }: { items: GstException[] }) {
  const td = "px-3 py-2 align-top";
  return (
    <div className="mt-3 overflow-x-auto rounded-lg bg-surface text-fg">
      <table className="w-full text-[13px]" aria-label="GST exceptions">
        <thead>
          <tr className={THEAD_ROW}>
            <th className={TH}>Voucher</th>
            <th className={TH}>Date</th>
            <th className={TH}>Issue</th>
            <th className={TH}>In the figures?</th>
          </tr>
        </thead>
        <tbody>
          {items.map((e, i) => (
            <tr key={`${e.voucher_id}-${e.kind}-${i}`} data-exception className="border-b border-line-soft">
              <td className={td}>
                <Link
                  href={voucherHref(e.voucher_id)}
                  className="font-medium text-brand hover:underline"
                >
                  {e.number}
                </Link>
                <span className="ml-1.5 text-[12px] text-muted">{e.type}</span>
              </td>
              <td className={cn(td, "whitespace-nowrap")}>
                {formatDisplayDate(e.date) || e.date}
              </td>
              <td className={td}>
                <b>{EXCEPTION_KIND[e.kind] ?? e.kind}</b>
                <span className="block text-muted">{e.message}</span>
              </td>
              <td className={td}>
                {e.treatment === "excluded" ? (
                  <span className="rounded-full bg-danger-bg px-2 py-0.5 text-[12px] font-semibold text-danger-fg">
                    Excluded
                  </span>
                ) : (
                  <span className="rounded-full bg-surface-muted px-2 py-0.5 text-[12px] font-semibold">
                    Included
                  </span>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
