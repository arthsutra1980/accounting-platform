import { Info } from "lucide-react";

import type { Action, ReviewIssues as Model, Row } from "@/lib/review-issues";
import { cn } from "@/lib/utils";

const CODES = "font-mono text-[11px] text-muted break-all";
const BUTTON =
  "rounded-lg border border-border bg-surface px-2.5 py-1 text-[12.5px] font-semibold text-brand hover:bg-brand-tint disabled:pointer-events-none disabled:opacity-50";

/**
 * The inbox checklist (plan 0019): what to fix before posting, what is worth
 * checking, and what is optional. An action without a handler isn't offered
 * (the reading can't be edited, or the document can't be discarded).
 */
export function ReviewIssues({
  issues,
  onEdit,
  onDiscard,
  busy = false,
}: {
  issues: Model;
  onEdit?: (action: Extract<Action, { kind: "edit" | "add-lines" }>) => void;
  onDiscard?: () => void;
  busy?: boolean;
}) {
  const { rootCause, fix, check, optional } = issues;
  if (!rootCause && !fix.length && !check.length && !optional.length)
    return null;

  const button = (action: Action) => {
    const run =
      action.kind === "discard"
        ? onDiscard
        : onEdit && (() => onEdit(action));
    if (!run) return null;
    return (
      <button
        key={action.label}
        type="button"
        onClick={run}
        disabled={busy}
        className={BUTTON}
      >
        {action.label}
      </button>
    );
  };

  const section = (title: string, rows: Row[], numbered = false) => {
    if (rows.length === 0) return null;
    const List = numbered ? "ol" : "ul";
    return (
      <section>
        <h5 className="mb-1 text-[12px] font-semibold text-muted">{title}</h5>
        <List
          className={cn(
            "divide-y divide-border",
            numbered && "rounded-lg border border-border"
          )}
        >
          {rows.map((row, i) => (
            <li
              key={row.key}
              data-exception={row.codes[0]}
              data-codes={row.codes.join(" ")}
              data-severity={row.severity}
              className={cn("flex gap-2.5 py-2", numbered && "px-3")}
            >
              {numbered && (
                <span
                  aria-hidden="true"
                  className="mt-0.5 flex size-5 shrink-0 items-center justify-center rounded-full border border-danger-fg text-[11px] font-semibold text-danger-fg"
                >
                  {i + 1}
                </span>
              )}
              <div className="min-w-0 flex-1 break-words">
                <p className="text-[13.5px] font-medium">{row.title}</p>
                <p className="text-[12.5px] text-muted">{row.detail}</p>
                {row.actions.length > 0 && (
                  <div className="mt-1.5 flex flex-wrap gap-2 empty:hidden">
                    {row.actions.map(button)}
                  </div>
                )}
                <p className={cn(CODES, "mt-1")}>{row.codes.join(" · ")}</p>
              </div>
            </li>
          ))}
        </List>
      </section>
    );
  };

  return (
    <div className="mb-3 space-y-3">
      {(fix.length > 0 || check.length > 0) && (
        <p
          data-exception-count
          className={cn(
            "inline-block rounded-full px-2.5 py-0.5 text-[12.5px] font-semibold",
            fix.length > 0
              ? "bg-warning-bg text-warning-fg"
              : "bg-surface-muted text-muted"
          )}
        >
          {fix.length > 0
            ? `Needs review · ${fix.length} to fix`
            : `${check.length} to check`}
        </p>
      )}
      {rootCause && (
        <div
          data-root-cause
          data-codes={rootCause.codes.join(" ")}
          className="flex gap-2 rounded-lg bg-surface-muted px-3 py-2"
        >
          <Info
            aria-hidden="true"
            className="mt-0.5 size-4 shrink-0 text-muted"
          />
          <div className="min-w-0 break-words">
            <p className="text-[13.5px] font-medium">{rootCause.title}</p>
            <p className="text-[12.5px] text-muted">{rootCause.detail}</p>
            <p className={cn(CODES, "mt-1")}>{rootCause.codes.join(" · ")}</p>
          </div>
        </div>
      )}
      {section("Fix before posting", fix, true)}
      {section("Worth checking", check)}
      {section("Optional", optional)}
    </div>
  );
}
