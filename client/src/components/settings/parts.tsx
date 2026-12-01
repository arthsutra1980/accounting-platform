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
        className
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
        tone === "muted" && "bg-surface-muted text-muted"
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
