import { Loader2 } from "lucide-react";

import type { DocumentRow } from "@/lib/api/auth-types";
import { documentPill } from "@/lib/inbox";
import { cn } from "@/lib/utils";

const TONES = {
  neutral: "bg-surface-muted text-muted",
  info: "bg-info-bg text-info-fg",
  warn: "bg-warning-bg text-warning-fg",
  good: "bg-success-bg text-success-fg",
  bad: "bg-danger-bg text-danger-fg",
};

const PILL =
  "inline-flex items-center gap-1 whitespace-nowrap rounded-full px-2.5 py-0.5 text-[11.5px] font-semibold";

/** The inbox pill: status plus what its vouchers say (lib/inbox documentPill). */
export function DocumentPill({
  doc,
}: {
  doc: Pick<DocumentRow, "status" | "vouchers">;
}) {
  const { label, tone, inFlight, hint } = documentPill(doc);
  return (
    <span className={cn(PILL, TONES[tone])} title={hint} data-pill={label}>
      {inFlight && <Loader2 className="size-3 animate-spin" aria-hidden />}
      {label}
    </span>
  );
}
