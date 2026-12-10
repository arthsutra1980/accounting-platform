"use client";

import { TriangleAlert } from "lucide-react";

import { EmptyPanel, ErrorPanel, TableSkeleton } from "@/components/books/page-parts";
import { SELECT } from "@/components/masters/parts";
import { registerXlsxUrl, type RegisterDirection } from "@/lib/api";
import { RATE_OPTIONS, type Col } from "@/lib/gst";
import { useGstRegister } from "@/lib/gst-queries";
import { statementRefusal } from "@/lib/masters";
import { useParties } from "@/lib/masters-queries";

import { GstTable, XlsxLink } from "./parts";

const T = (key: string, label: string): Col => ({ key, label });
const M = (key: string, label: string): Col => ({ key, label, kind: "money" });
const COLS: Col[] = [
  T("number", "Voucher"),
  { key: "date", label: "Date", kind: "date" },
  T("party_name", "Party"),
  T("gstin", "GSTIN"),
  T("invoice_no", "Invoice no."),
  T("place_of_supply", "Place of supply"),
  T("reverse_charge", "Reverse charge"),
  { key: "rate", label: "Rate %", kind: "num" },
  M("taxable", "Taxable"),
  M("igst", "IGST"),
  M("cgst", "CGST"),
  M("sgst", "SGST"),
  M("cess", "Cess"),
  M("total", "Total"),
];

export function RegisterTab({
  dir,
  period,
  fy,
  party,
  rate,
  onFilter,
}: {
  dir: RegisterDirection;
  period: string;
  fy: string;
  party: string;
  rate: string;
  onFilter: (patch: { party?: string; rate?: string }) => void;
}) {
  const parties = useParties(fy || null);
  const q = useGstRegister(dir, { period, partyLedgerId: party, gstRate: rate });
  // output = customers, input = suppliers
  const list =
    (dir === "output" ? parties.data?.customers : parties.data?.suppliers) ?? [];
  const refusal = statementRefusal(q.error);

  let body: React.ReactNode;
  if (refusal)
    body = (
      <EmptyPanel icon={TriangleAlert} title="Can't show the register">
        {refusal}
      </EmptyPanel>
    );
  else if (q.isError)
    body = <ErrorPanel what="the register" onRetry={() => q.refetch()} />;
  else if (q.isLoading || !q.data) body = <TableSkeleton rows={8} />;
  else {
    const rows = q.data.rows ?? [];
    const t = q.data.totals ?? {};
    body = (
      <GstTable
        id={dir}
        title={dir === "output" ? "Output tax register" : "Input tax register"}
        note={
          dir === "output"
            ? "Sales, with credit notes as negative rows."
            : "Purchases, with debit notes as negative rows."
        }
        cols={COLS}
        rows={rows.map((r) => ({
          ...r,
          // E-C7: Y/N as the Excel export; blank from a pre-E server
          reverse_charge:
            r.reverse_charge === undefined ? "" : r.reverse_charge ? "Yes" : "No",
        }))}
        totals={rows.length ? { ...t, number: undefined } : null}
        empty="No GST entries match these filters in this period."
      />
    );
  }

  return (
    <div>
      <div className="flex flex-wrap items-end gap-2 border-b border-border px-4 py-3 print:hidden">
        <select
          aria-label="Party"
          name="party"
          value={party}
          onChange={(e) => onFilter({ party: e.target.value })}
          className={SELECT}
        >
          <option value="">All parties</option>
          {list.map((p) => (
            <option key={p.ledger_id} value={p.ledger_id}>
              {p.name}
            </option>
          ))}
          {party && !list.some((p) => p.ledger_id === party) && (
            <option value={party}>Selected party</option>
          )}
        </select>
        <select
          aria-label="GST rate"
          name="rate"
          value={rate}
          onChange={(e) => onFilter({ rate: e.target.value })}
          className={SELECT}
        >
          <option value="">All rates</option>
          {[...new Set([...RATE_OPTIONS, ...(rate ? [rate] : [])])].map((r) => (
            <option key={r} value={r}>
              {r}%
            </option>
          ))}
        </select>
        <span className="ml-auto" />
        <XlsxLink
          href={registerXlsxUrl(dir, { period, partyLedgerId: party, gstRate: rate })}
          label="Register Excel"
        />
      </div>
      {body}
    </div>
  );
}
