import { Loader2 } from "lucide-react";

import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

/** A white settings card with an optional title row. */
export function Panel({
  title,
  aside,
  children,
  className,
}: {
  title?: React.ReactNode;
  aside?: React.ReactNode;
  children: React.ReactNode;
  className?: string;
}) {
  return (
    <section
      className={cn(
        "rounded-[var(--radius)] border border-border bg-surface p-5 shadow-[var(--shadow-card)]",
        className,
      )}
    >
      {(title || aside) && (
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          {title && (
            <h2 className="font-display text-[16px] font-semibold">{title}</h2>
          )}
          {aside}
        </div>
      )}
      {children}
    </section>
  );
}

/** A refusal or note from the server, shown inline. */
export function Notice({
  tone = "muted",
  children,
}: {
  tone?: "muted" | "warn" | "bad";
  children: React.ReactNode;
}) {
  return (
    <p
      role={tone === "bad" ? "alert" : undefined}
      className={cn(
        "rounded-lg px-3.5 py-2.5 text-[13px]",
        tone === "bad" && "bg-danger-bg text-danger-fg",
        tone === "warn" && "bg-warning-bg text-warning-fg",
        tone === "muted" && "bg-surface-muted text-muted",
      )}
    >
      {children}
    </p>
  );
}

export function ReadRow({ label, value }: { label: string; value?: string }) {
  return (
    <div className="flex items-center justify-between gap-4 border-b border-line-soft py-2.5 last:border-0">
      <span className="text-[13px] text-muted">{label}</span>
      <span className="text-right text-[13.5px] font-medium text-fg">
        {value || "—"}
      </span>
    </div>
  );
}

/**
 * A small modal for a confirm step (reason prompt, close, final lock). The
 * server's refusal is shown inside it and the dialog stays open.
 */
export function Dialog({
  title,
  children,
  confirmLabel,
  confirmTone = "primary",
  onConfirm,
  onClose,
  busy,
  disabled,
  error,
  wide,
  hideCancel,
}: {
  title: string;
  children?: React.ReactNode;
  confirmLabel: string;
  confirmTone?: "primary" | "danger";
  onConfirm: () => void;
  onClose: () => void;
  busy?: boolean;
  disabled?: boolean;
  error?: string | null;
  /** a wider panel (tables inside the dialog) */
  wide?: boolean;
  /** no Cancel button — for a result step where nothing is left to cancel */
  hideCancel?: boolean;
}) {
  return (
    <div
      className="fixed inset-0 z-[60] grid place-items-center bg-black/30 p-4"
      onMouseDown={onClose}
      onKeyDown={(e) => e.key === "Escape" && onClose()}
      role="dialog"
      aria-modal="true"
      aria-label={title}
    >
      <form
        onSubmit={(e) => {
          e.preventDefault();
          if (!disabled && !busy) onConfirm();
        }}
        onMouseDown={(e) => e.stopPropagation()}
        className={cn(
          "max-h-[90vh] w-full space-y-3 overflow-y-auto rounded-[16px] border border-border bg-surface p-5 shadow-2xl",
          wide ? "max-w-2xl" : "max-w-md",
        )}
      >
        <h2 className="font-display text-[17px] font-semibold">{title}</h2>
        {children}
        {error && <Notice tone="bad">{error}</Notice>}
        <div className="flex justify-end gap-2 pt-1">
          {!hideCancel && (
            <Button type="button" variant="outline" size="sm" onClick={onClose}>
              Cancel
            </Button>
          )}
          <Button
            type="submit"
            size="sm"
            variant={confirmTone}
            disabled={disabled || busy}
          >
            {busy && <Loader2 className="size-4 animate-spin" />}
            {confirmLabel}
          </Button>
        </div>
      </form>
    </div>
  );
}
