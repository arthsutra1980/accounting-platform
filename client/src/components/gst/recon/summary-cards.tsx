"use client";

import type { ReconHeads, GstReconSummary } from "@/lib/api";
import { fmtMoney } from "@/lib/gst";
import { HEAD_KEYS, HEAD_LABEL, headsTotal } from "@/lib/gst-recon";
import { cn } from "@/lib/utils";

const CARDS: { key: keyof GstReconSummary; label: string; tone?: "ok" | "bad" | "warn" }[] = [
  { key: "itc_books", label: "ITC per books" },
  { key: "itc_portal", label: "ITC per portal" },
  { key: "eligible", label: "Eligible to claim", tone: "ok" },
  { key: "at_risk", label: "At risk (not in portal)", tone: "bad" },
  { key: "mismatch", label: "Amount mismatch", tone: "warn" },
  { key: "not_in_books", label: "In portal, not in books", tone: "warn" },
];
const TONE = {
  ok: "border-l-4 border-l-success-fg",
  bad: "border-l-4 border-l-danger-fg",
  warn: "border-l-4 border-l-warning-fg",
};

function Card({ label, heads, tone }: { label: string; heads: ReconHeads | undefined; tone?: keyof typeof TONE }) {
  return (
    <div
      data-card={label}
      className={cn("rounded-xl border border-border bg-surface p-4", tone && TONE[tone])}
    >
      <p className="text-xs font-medium uppercase tracking-wide text-muted-2">{label}</p>
      <p data-total className="tabular mt-1 text-[20px] font-semibold">
        {fmtMoney(headsTotal(heads) ?? undefined)}
      </p>
      <p data-heads className="mt-1 text-[12px] text-muted">
        {HEAD_KEYS.map((k) => `${HEAD_LABEL[k]} ${fmtMoney(heads?.[k] ?? "0.00")}`).join(" · ")}
      </p>
    </div>
  );
}

/** ITC summary (D-C7): totals with the per-head split underneath. */
export function SummaryCards({ summary }: { summary: GstReconSummary }) {
  return (
    <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-3">
      {CARDS.map((c) => (
        <Card key={c.key} label={c.label} heads={summary?.[c.key]} tone={c.tone} />
      ))}
    </div>
  );
}
