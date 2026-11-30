import { CheckCircle2, TriangleAlert } from "lucide-react";

import { cn } from "@/lib/utils";

const PILL =
  "inline-flex items-center gap-1 whitespace-nowrap rounded-full px-2.5 py-0.5 text-xs font-medium";

const STATUS: Record<string, string> = {
  draft: "bg-warning-bg text-warning-fg",
  posted: "bg-success-bg text-success-fg",
  cancelled: "bg-danger-bg text-danger-fg",
};

export function VoucherStatusPill({
  voucher,
}: {
  voucher: { status: string; reversal_voucher_id: string | null };
}) {
  const reversed = voucher.status === "posted" && voucher.reversal_voucher_id;
  return (
    <span
      className={cn(
        PILL,
        "capitalize",
        STATUS[voucher.status] ?? "bg-surface-muted text-muted"
      )}
    >
      {voucher.status}
      {reversed ? " · reversed" : ""}
    </span>
  );
}

export function BalancedBadge({ balanced }: { balanced: boolean }) {
  return (
    <span
      className={cn(
        PILL,
        balanced
          ? "bg-success-bg text-success-fg"
          : "bg-danger-bg text-danger-fg"
      )}
    >
      {balanced ? (
        <CheckCircle2 className="size-3.5" />
      ) : (
        <TriangleAlert className="size-3.5" />
      )}
      {balanced ? "Balanced" : "Not balanced"}
    </span>
  );
}

export const sourceLabel = (source: string) =>
  source === "extraction"
    ? "AI extraction"
    : source === "manual"
      ? "Manual"
      : source;
