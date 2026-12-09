import { cn } from "@/lib/utils";

/**
 * Plan 0018 E-C3: the purchase "Reverse charge" box. Pre-ticked from the
 * supplier's `reverse_charge_default`; on a debit note it is read-only and
 * shows the original's value (the server takes it from the original).
 */
export function ReverseChargeField({
  checked,
  onChange,
  readOnly = false,
  hint,
}: {
  checked: boolean;
  onChange?: (checked: boolean) => void;
  readOnly?: boolean;
  /** shown under the box, e.g. "follows the original invoice" */
  hint?: string;
}) {
  return (
    <div className="sm:col-span-2">
      <label
        className={cn(
          "inline-flex items-center gap-2 text-[13px] font-medium text-fg",
          readOnly ? "cursor-default" : "cursor-pointer"
        )}
      >
        <input
          type="checkbox"
          name="reverseCharge"
          checked={checked}
          disabled={readOnly}
          onChange={(e) => onChange?.(e.target.checked)}
        />
        Reverse charge
        <span className="font-normal text-muted">
          — you pay the GST, the supplier is owed the taxable value only
        </span>
      </label>
      {hint && <p className="mt-0.5 text-[12px] text-muted">{hint}</p>}
    </div>
  );
}
