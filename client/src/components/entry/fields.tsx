import { cn } from "@/lib/utils";

export const FIELD =
  "h-9 w-full rounded-lg border border-border bg-surface px-2.5 text-[13.5px] text-fg focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-50";

export function Field({
  label,
  children,
  className,
}: {
  label: string;
  children: React.ReactNode;
  className?: string;
}) {
  return (
    <label className={cn("block min-w-0", className)}>
      <span className="mb-1 block text-[12px] font-medium text-muted">
        {label}
      </span>
      {children}
    </label>
  );
}

/**
 * A controlled select that always has an option for "nothing selected"
 * (conventions: a value matching no option silently shows the first one).
 */
export function Select({
  name,
  value,
  onChange,
  options,
  placeholder,
  disabled,
}: {
  name: string;
  value: string;
  onChange: (value: string) => void;
  options: { value: string; label: string }[];
  placeholder?: string;
  disabled?: boolean;
}) {
  return (
    <select
      name={name}
      value={value}
      disabled={disabled}
      onChange={(e) => onChange(e.target.value)}
      className={FIELD}
    >
      {placeholder !== undefined && <option value="">{placeholder}</option>}
      {options.map((o) => (
        <option key={o.value} value={o.value}>
          {o.label}
        </option>
      ))}
    </select>
  );
}
