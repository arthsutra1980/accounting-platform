import { Loader2 } from "lucide-react";

import type { Stage, StageState } from "@/lib/lifecycle";
import { cn } from "@/lib/utils";

/** The mockup's `.step` states; `active` is ours, for a job still running. */
const STATES: Record<
  StageState,
  { row: string; no: string; spoken: string }
> = {
  ok: {
    row: "border-border",
    no: "bg-brand-subtle text-brand-subtle-fg",
    spoken: "done",
  },
  active: {
    row: "border-brand",
    no: "bg-brand-subtle text-brand-subtle-fg",
    spoken: "in progress",
  },
  hold: {
    row: "border-warning-fg",
    no: "bg-warning-bg text-warning-fg",
    spoken: "needs attention",
  },
  stop: {
    row: "border-danger-fg",
    no: "bg-danger-bg text-danger-fg",
    spoken: "stopped",
  },
  off: {
    row: "border-border opacity-45",
    no: "bg-brand-subtle text-brand-subtle-fg",
    spoken: "not reached",
  },
};

export function LifecycleStepper({ stages }: { stages: Stage[] }) {
  return (
    <ol className="grid gap-2" aria-label="Document lifecycle">
      {stages.map((s, i) => (
        <li
          key={s.id}
          data-stage={s.id}
          data-state={s.state}
          className={cn(
            "grid grid-cols-[30px_minmax(0,1fr)] items-start gap-[11px] rounded-[10px] border bg-surface px-[13px] py-2.5 shadow-[var(--shadow-card)]",
            STATES[s.state].row
          )}
        >
          <span
            className={cn(
              "grid size-[26px] place-items-center rounded-full font-mono text-[11px] font-semibold",
              STATES[s.state].no
            )}
            aria-hidden
          >
            {s.state === "active" ? (
              <Loader2 className="size-3.5 animate-spin" />
            ) : (
              i + 1
            )}
          </span>
          <div className="min-w-0">
            <b className="text-[13.5px]">{s.title}</b>
            <span className="sr-only"> ({STATES[s.state].spoken})</span>
            <p className="break-words text-[13px]">{s.note}</p>
          </div>
        </li>
      ))}
    </ol>
  );
}
