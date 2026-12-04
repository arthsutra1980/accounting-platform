import type { LucideIcon } from "lucide-react";

import { cn } from "@/lib/utils";

/**
 * A per-row text button. With a `reason` it is off but stays focusable, and
 * the reason is its tooltip (a `disabled` button can't be reached by keyboard).
 */
export function RowAction({
  icon: Icon,
  label,
  name,
  reason,
  danger,
  onClick,
}: {
  icon: LucideIcon;
  label: string;
  /** the row's name, for the accessible label */
  name: string;
  reason?: string | null;
  danger?: boolean;
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      aria-label={`${label} ${name}`}
      aria-disabled={reason ? true : undefined}
      title={reason ?? undefined}
      onClick={reason ? undefined : onClick}
      className={cn(
        "inline-flex items-center gap-1 rounded-md px-2 py-1 text-[12.5px] font-medium text-muted",
        reason
          ? "cursor-not-allowed opacity-45"
          : cn(
              "hover:bg-surface-muted hover:text-fg",
              danger && "hover:text-danger-fg"
            )
      )}
    >
      <Icon className="size-3.5" /> {label}
    </button>
  );
}
