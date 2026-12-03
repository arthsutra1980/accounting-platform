import Link from "next/link";

import type { StockNotCounted } from "@/lib/api";
import { money } from "@/lib/money";
import { STOCK_HREF } from "@/lib/stock";

export const belowZeroMessage = (count: number) =>
  `${count} ${count === 1 ? "item is" : "items are"} below zero and ${
    count === 1 ? "counts" : "count"
  } as ₹0 in closing stock`;

export const UNTRACKED_NOTE =
  "Stock isn't tracked for this company — closing stock is ₹0, so gross profit treats all purchases as sold";
/** tracking off, but stock records kept from before still carry a value (D3) */
export const UNTRACKED_WITH_VALUE_NOTE =
  "Stock tracking is off for this company — closing stock is still valued from the stock records already kept";

/** What qualifies the closing stock figure on the P&L and Balance Sheet. */
export function StockWarnings({
  notCounted,
  tracking,
  closingStock,
}: {
  notCounted: StockNotCounted[];
  tracking: boolean;
  closingStock: string;
}) {
  if (tracking && notCounted.length === 0) return null;
  const box = "px-4 py-3 text-[13px]";
  return (
    <div className="border-b border-border">
      {notCounted.length > 0 && (
        <p data-warning="below-zero" className={`${box} bg-warning-bg text-warning-fg`}>
          {belowZeroMessage(notCounted.length)} ({notCounted.map((i) => i.name).join(", ")}).{" "}
          <Link href={STOCK_HREF} className="font-semibold underline print:hidden">
            Open the Stock page
          </Link>
        </p>
      )}
      {!tracking && (
        <p data-warning="untracked" className={`${box} bg-surface-muted text-muted`}>
          {money(closingStock).isZero ? UNTRACKED_NOTE : UNTRACKED_WITH_VALUE_NOTE}.
        </p>
      )}
    </div>
  );
}
