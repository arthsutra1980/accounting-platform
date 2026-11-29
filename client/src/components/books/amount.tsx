import { money } from "@/lib/money";
import { cn } from "@/lib/utils";

/** A Dr or Cr cell: the engine's decimal string, blank side shown as a dash. */
export function Amount({
  value,
  side,
  className,
}: {
  value: string | null;
  side?: "dr" | "cr";
  className?: string;
}) {
  const m = value === null ? null : money(value);
  if (!m) return <span className={cn("tabular", className)}>—</span>;
  if (m.isZero) return <span className="text-muted-2">—</span>;
  return (
    <span
      className={cn(
        "tabular whitespace-nowrap",
        side === "dr" && "text-dr",
        side === "cr" && "text-cr",
        className
      )}
    >
      {m.formatted}
    </span>
  );
}
