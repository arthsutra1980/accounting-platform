import { Loader2 } from "lucide-react";

import { isInFlight, statusMeta } from "@/lib/inbox";
import { cn } from "@/lib/utils";

const TONES = {
  neutral: "bg-surface-muted text-muted",
  info: "bg-info-bg text-info-fg",
  warn: "bg-warning-bg text-warning-fg",
  good: "bg-success-bg text-success-fg",
  bad: "bg-danger-bg text-danger-fg",
};

export function DocumentStatusPill({ status }: { status: string }) {
  const { label, tone } = statusMeta(status);
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1 whitespace-nowrap rounded-full px-2.5 py-0.5 text-[11.5px] font-semibold",
        TONES[tone]
      )}
    >
      {isInFlight(status) && (
        <Loader2 className="size-3 animate-spin" aria-hidden />
      )}
      {label}
    </span>
  );
}
