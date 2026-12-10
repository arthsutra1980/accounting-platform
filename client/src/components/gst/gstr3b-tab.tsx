"use client";

import { TriangleAlert } from "lucide-react";

import { EmptyPanel, ErrorPanel, TableSkeleton } from "@/components/books/page-parts";
import { gstr3bXlsxUrl, type Gstr3b, type Money3b } from "@/lib/api";
import { useGstr3b, useGstr3bRecon } from "@/lib/gst-queries";
import { isNoReconRun } from "@/lib/gst-recon";
import { statementRefusal } from "@/lib/masters";
import { paiseToDecimal, sumPaise } from "@/lib/money";

import { GstTable, XlsxLink } from "./parts";
import type { Col } from "@/lib/gst";

const M = (key: string, label: string): Col => ({ key, label, kind: "money" });
const T = (key: string, label: string): Col => ({ key, label });
const TAX5 = [M("taxable", "Taxable value"), M("igst", "IGST"), M("cgst", "CGST"), M("sgst", "SGST"), M("cess", "Cess")];
const TAX4 = [M("igst", "IGST"), M("cgst", "CGST"), M("sgst", "SGST"), M("cess", "Cess")];

/** A section value the server left out reads as nothing, not as zero. */
const line = (label: string, v: Money3b | undefined) => ({
  label,
  taxable: v?.taxable,
  igst: v?.igst,
  cgst: v?.cgst,
  sgst: v?.sgst,
  cess: v?.cess,
});

/** Books and reconciliation figures of one 4(…) row, side by side. */
const both = (label: string, books: Money3b | undefined, rec: Money3b | undefined) => ({
  label,
  igst: books?.igst,
  cgst: books?.cgst,
  sgst: books?.sgst,
  cess: books?.cess,
  r_igst: rec?.igst,
  r_cgst: rec?.cgst,
  r_sgst: rec?.sgst,
  r_cess: rec?.cess,
});

/**
 * 6.1 total cash for a head (E-C7): forward-charge cash + the RCM cash, summed
 * exactly; undefined when the server sent neither.
 */
export function totalCash(h: { cash?: string; rcm?: { cash?: string } }) {
  if (h.cash === undefined && h.rcm?.cash === undefined) return undefined;
  const sum = sumPaise([h.cash ?? "0.00", h.rcm?.cash ?? "0.00"]);
  return sum === null ? undefined : paiseToDecimal(sum);
}

function Tables({ d, recon }: { d: Gstr3b; recon?: Gstr3b | null }) {
  const s31 = d["3_1"];
  const s4 = d["4"];
  const s5 = d["5"];
  const heads = d["6_1"]?.heads ?? [];
  return (
    <div className="divide-y divide-border">
      <GstTable
        id="3.1"
        title="3.1 Outward supplies and inward supplies liable to reverse charge"
        cols={[T("label", "Nature of supplies"), ...TAX5]}
        rows={[
          line("(a) Outward taxable supplies (other than zero rated, nil rated and exempted)", s31?.a),
          line("(b) Outward taxable supplies (zero rated)", s31?.b),
          line("(c) Other outward supplies (nil rated, exempted)", s31?.c),
          line("(d) Inward supplies (liable to reverse charge)", s31?.d),
          line("(e) Non-GST outward supplies", s31?.e),
        ]}
      />
      {recon ? (
        <GstTable
          id="4"
          title="4 Eligible ITC"
          note="Books figures are what 3B uses; the reconciliation columns show what the portal-matched ITC would be. Nothing is replaced automatically."
          cols={[
            T("label", "Details"),
            M("igst", "IGST (books)"),
            M("cgst", "CGST (books)"),
            M("sgst", "SGST (books)"),
            M("cess", "Cess (books)"),
            M("r_igst", "IGST (reconciliation)"),
            M("r_cgst", "CGST (reconciliation)"),
            M("r_sgst", "SGST (reconciliation)"),
            M("r_cess", "Cess (reconciliation)"),
          ]}
          rows={[
            // a3 is always books (E-C7), so both columns carry it
            both("(A)(3) Inward supplies liable to reverse charge", s4?.a3, recon["4"]?.a3 ?? s4?.a3),
            both("(A)(5) All other ITC", s4?.a5, recon["4"]?.a5),
            both("(B)(2) ITC reversed — others (debit notes)", s4?.b2, recon["4"]?.b2),
            both("(D) Ineligible ITC", s4?.d, recon["4"]?.d),
            both("Net ITC available", s4?.net, recon["4"]?.net),
          ]}
        />
      ) : (
        <GstTable
          id="4"
          title="4 Eligible ITC"
          note="ITC as per books."
          cols={[T("label", "Details"), ...TAX4]}
          rows={[
            line("(A)(3) Inward supplies liable to reverse charge", s4?.a3),
            line("(A)(5) All other ITC", s4?.a5),
            line("(B)(2) ITC reversed — others (debit notes)", s4?.b2),
            line("(D) Ineligible ITC", s4?.d),
            line("Net ITC available", s4?.net),
          ]}
        />
      )}
      <GstTable
        id="5"
        title="5 Exempt, nil-rated and non-GST inward supplies"
        cols={[T("label", "Nature of supplies"), M("value", "Value")]}
        rows={[
          { label: "Inter-State supplies", value: s5?.inter },
          { label: "Intra-State supplies", value: s5?.intra },
        ]}
      />
      <GstTable
        id="6.1"
        title="6.1 Payment of tax"
        cols={[
          T("head", "Tax head"),
          M("liability", "Tax payable"),
          M("by_igst", "Paid by IGST credit"),
          M("by_cgst", "Paid by CGST credit"),
          M("by_sgst", "Paid by SGST credit"),
          M("by_cess", "Paid by cess credit"),
          M("cash", "Paid in cash"),
          M("rcm_liability", "Reverse charge payable"),
          M("rcm_cash", "Reverse charge paid in cash"),
          M("total_cash", "Total cash"),
          M("carry_forward", "Credit carried forward"),
        ]}
        note="Reverse-charge tax is always paid in cash; ITC never sets it off."
        rows={heads.map((h) => ({
          head: h.head,
          liability: h.liability,
          by_igst: h.paid_by?.igst,
          by_cgst: h.paid_by?.cgst,
          by_sgst: h.paid_by?.sgst,
          by_cess: h.paid_by?.cess,
          cash: h.cash,
          rcm_liability: h.rcm?.liability,
          rcm_cash: h.rcm?.cash,
          total_cash: totalCash(h),
          carry_forward: h.carry_forward,
        }))}
      />
    </div>
  );
}

export function Gstr3bTab({ period }: { period: string }) {
  const q = useGstr3b(period);
  // the same return with ITC from the latest reconciliation run (plan 0018 D-C7);
  // a 409 only means no run yet — said quietly, never as an error
  const rq = useGstr3bRecon(period);
  const recon = rq.data?.itc_basis === "reconciliation" ? rq.data : null;
  const noRun = !recon && !!rq.error && isNoReconRun(rq.error);
  const refusal = statementRefusal(q.error);
  if (refusal)
    return (
      <EmptyPanel icon={TriangleAlert} title="Can't show GSTR-3B">
        {refusal}
      </EmptyPanel>
    );
  if (q.isError) return <ErrorPanel what="GSTR-3B" onRetry={() => q.refetch()} />;
  if (q.isLoading || !q.data) return <TableSkeleton rows={8} />;
  const books = q.data.itc_basis === "books";
  return (
    <div>
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border px-4 py-3 print:hidden">
        <p data-itc-basis className="text-[13px] text-muted">
          <b className="text-fg">{books ? "ITC as per books" : "ITC as per reconciliation"}</b>
          {recon && (
            <span data-recon-note>
              {" "}
              — and as per reconciliation{recon.itc_run_id ? ` (latest run)` : ""}, side by side.
            </span>
          )}
          {noRun && (
            <span data-no-recon className="text-muted-2">
              {" "}
              — No reconciliation run for this period
            </span>
          )}
        </p>
        <XlsxLink href={gstr3bXlsxUrl(period)} label="GSTR-3B Excel" />
      </div>
      <Tables d={q.data} recon={recon} />
    </div>
  );
}
