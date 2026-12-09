"use client";

import { TriangleAlert } from "lucide-react";

import { EmptyPanel, ErrorPanel, TableSkeleton } from "@/components/books/page-parts";
import { gstr3bXlsxUrl, type Gstr3b, type Money3b } from "@/lib/api";
import { useGstr3b } from "@/lib/gst-queries";
import { statementRefusal } from "@/lib/masters";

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

function Tables({ d }: { d: Gstr3b }) {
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
      <GstTable
        id="4"
        title="4 Eligible ITC"
        note="ITC as per books — Reconciliation against GSTR-2B is a later step."
        cols={[T("label", "Details"), ...TAX4]}
        rows={[
          line("(A)(5) All other ITC", s4?.a5),
          line("(B)(2) ITC reversed — others (debit notes)", s4?.b2),
          line("(D) Ineligible ITC", s4?.d),
          line("Net ITC available", s4?.net),
        ]}
      />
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
          M("cash", "Paid in cash"),
          M("carry_forward", "Credit carried forward"),
        ]}
        rows={heads.map((h) => ({
          head: h.head,
          liability: h.liability,
          by_igst: h.paid_by?.igst,
          by_cgst: h.paid_by?.cgst,
          by_sgst: h.paid_by?.sgst,
          cash: h.cash,
          carry_forward: h.carry_forward,
        }))}
      />
    </div>
  );
}

export function Gstr3bTab({ period }: { period: string }) {
  const q = useGstr3b(period);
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
          {books && " — not yet matched with GSTR-2B."}
        </p>
        <XlsxLink href={gstr3bXlsxUrl(period)} label="GSTR-3B Excel" />
      </div>
      <Tables d={q.data} />
    </div>
  );
}
