import { ChevronDown, ChevronRight } from "lucide-react";

/** A line's label as the button that shows or hides what is under it. */
export function ExpandToggle({
  open,
  onToggle,
  children,
}: {
  open: boolean;
  onToggle: () => void;
  children: React.ReactNode;
}) {
  const Icon = open ? ChevronDown : ChevronRight;
  return (
    <button
      type="button"
      aria-expanded={open}
      onClick={onToggle}
      className="inline-flex items-center gap-1 text-left hover:text-brand focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
    >
      <Icon className="size-3.5 shrink-0 text-muted print:hidden" />
      {children}
    </button>
  );
}
