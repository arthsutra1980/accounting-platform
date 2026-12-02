import Link from "next/link";

import type { VoucherItemLine } from "@/lib/api/types";
import { money } from "@/lib/money";
import { formatGstRate, formatQty, formatRate, movementsHref } from "@/lib/stock";
import { cn } from "@/lib/utils";

/**
 * S8 `items`: the voucher's item lines as the server stored them. Contra
 * lines (a cancellation, reversal or opening re-post) are marked.
 */
export function VoucherItems({ items }: { items: VoucherItemLine[] }) {
  if (items.length === 0) return null;
  const th = "px-4 py-2.5 font-semibold";
  const td = "px-4 py-2.5";
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-[13px]" aria-label="Items">
        <thead>
          <tr className="border-b border-border text-left text-[12px] uppercase tracking-wide text-muted-2">
            <th className={th}>Item</th>
            <th className={cn(th, "text-right")}>Qty</th>
            <th className={cn(th, "text-right")}>Rate</th>
            <th className={cn(th, "text-right")}>Value</th>
            <th className={cn(th, "text-right")}>GST</th>
          </tr>
        </thead>
        <tbody>
          {items.map((it) => (
            <tr
              key={it.line_no}
              data-contra={it.is_contra || undefined}
              className={cn("border-b border-line-soft last:border-0", it.is_contra && "text-muted")}
            >
              <td className={td}>
                <Link href={movementsHref(it.stock_item_id)} className="font-medium text-fg hover:text-brand">
                  {it.name}
                </Link>
                {it.is_contra && (
                  <span className="ml-2 inline-flex rounded-full bg-warning-bg px-2 py-0.5 text-[11px] font-medium text-warning-fg">
                    Contra
                  </span>
                )}
              </td>
              <td className={cn(td, "text-right tabular whitespace-nowrap")}>
                {formatQty(it.qty)} {it.unit}
              </td>
              <td className={cn(td, "text-right tabular")}>{formatRate(it.rate)}</td>
              <td className={cn(td, "text-right tabular")}>{money(it.value).formatted}</td>
              <td className={cn(td, "text-right")}>{formatGstRate(it.gst_rate)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
