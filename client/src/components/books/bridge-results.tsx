import Link from "next/link";

import type { BridgeItem } from "@/lib/api/types";
import { cn } from "@/lib/utils";

const TONE: Record<BridgeItem["status"], string> = {
  created: "bg-success-bg text-success-fg",
  existing: "bg-surface-muted text-muted",
  error: "bg-danger-bg text-danger-fg",
};

const LABEL: Record<BridgeItem["status"], string> = {
  created: "Draft created",
  existing: "Already booked",
  error: "Not booked",
};

/**
 * Stock refusals (plan 0012b): the server's message names every line; this
 * adds only what to do next. Never decides anything itself (P4).
 */
const HINT: Record<string, string> = {
  STOCK_UNRESOLVED:
    "Resolve these lines in the reading above (choose or create an item, or mark not stock), then approve again.",
  STOCK_TOTAL_MISMATCH:
    "The stock lines add up to more than the invoice's sales/purchase amount. Check the quantities and amounts, then approve again.",
};

/** One line per invoice: what the bridge did, and a link to its voucher. */
export function BridgeResults({
  items,
  errorAction,
}: {
  items: BridgeItem[];
  errorAction?: (item: BridgeItem) => React.ReactNode;
}) {
  return (
    <ul className="space-y-2">
      {items.map((item) => (
        <li
          key={item.invoice_index}
          className="flex flex-wrap items-center gap-x-2.5 gap-y-1 text-[13px]"
        >
          <span className="text-muted">Invoice {item.invoice_index + 1}</span>
          <span
            className={cn(
              "rounded-full px-2.5 py-0.5 text-xs font-medium",
              TONE[item.status]
            )}
          >
            {LABEL[item.status]}
            {item.status === "existing" && item.voucher_status
              ? ` (${item.voucher_status})`
              : ""}
          </span>
          {item.error_code && (
            <code className="font-mono text-[11px] text-danger-fg">
              {item.error_code}
            </code>
          )}
          {item.voucher_id && (
            <Link
              href={`/books/vouchers/${item.voucher_id}`}
              className="font-medium text-brand hover:underline"
            >
              {item.voucher_status === "draft"
                ? "Review draft"
                : "View voucher"}{" "}
              →
            </Link>
          )}
          {item.message && (
            <span
              data-bridge-message
              className="basis-full whitespace-pre-line break-words text-muted"
            >
              {item.message}
            </span>
          )}
          {item.status === "error" &&
            item.error_code &&
            Object.hasOwn(HINT, item.error_code) && (
              <span data-bridge-hint className="basis-full text-[12.5px] text-fg">
                {HINT[item.error_code]}
              </span>
            )}
          {item.status === "error" && errorAction?.(item)}
        </li>
      ))}
    </ul>
  );
}
