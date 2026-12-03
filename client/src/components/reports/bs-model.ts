/** Balance Sheet wording and CSV (plan 0014 D9). Every amount is the server's. */
import type {
  BalanceSheet,
  BalanceSheetGroup,
  BalanceSheetLedger,
} from "@/lib/api";
import { money } from "@/lib/money";

import type { CsvValue } from "./csv";
import { isNegative, magnitude } from "./figures";

export type BsSide = "assets" | "liabilities";

export const STOCK_LINE = "Closing stock (from stock items)";

export const ledgerLabel = (l: BalanceSheetLedger) =>
  l.source === "stock_items" ? STOCK_LINE : l.name;

/** A moved node holds balances that sit opposite to their group's usual side. */
export const groupLabel = (g: BalanceSheetGroup, side: BsSide) =>
  g.moved
    ? `${g.name} (${side === "assets" ? "debit" : "credit"} balances)`
    : g.name;

/**
 * The line a group's party ledgers collapse into. The side names them; in a
 * moved node they come from the other side (a customer's advance stays a
 * customer though it is shown under liabilities).
 */
export const partyLineLabel = (
  side: BsSide,
  moved: boolean,
  count: number
) =>
  `${(side === "assets") !== moved ? "Customers" : "Suppliers"} (${count})`;

export const profitLabel = (currentProfit: string) =>
  isNegative(currentProfit)
    ? "Less: Loss for the period"
    : "Add: Profit for the period";

export type BsStatus = {
  kind: "balanced" | "opening" | "unbalanced";
  message: string;
};

export function bsStatus(s: BalanceSheet): BsStatus {
  if (!s.balanced)
    return {
      kind: "unbalanced",
      message: `Not balanced — difference ${money(s.difference).formatted}`,
    };
  if (money(s.opening_difference).isZero)
    return { kind: "balanced", message: "Balanced" };
  return {
    kind: "opening",
    message: `Balanced — opening balances differ by ${magnitude(s.opening_difference)}: enter the matching capital or liabilities in Settings → Opening balances`,
  };
}

/** Every group and ledger written out; amounts exactly as the API sent them. */
export function bsRows(s: BalanceSheet): CsvValue[][] {
  const rows: CsvValue[][] = [["Side", "Group", "Ledger", "Amount"]];
  const groups = (
    title: string,
    side: BsSide,
    list: BalanceSheetGroup[],
    parent = ""
  ) => {
    for (const g of list) {
      const path = `${parent}${groupLabel(g, side)}`;
      rows.push([title, path, "", g.amount]);
      for (const l of g.ledgers)
        rows.push([title, path, ledgerLabel(l), l.amount]);
      groups(title, side, g.children, `${path} / `);
    }
  };
  const left = "Equity & liabilities";
  groups(left, "liabilities", s.equity.groups);
  rows.push([left, profitLabel(s.current_profit), "", s.current_profit]);
  groups(left, "liabilities", s.liabilities.groups);
  rows.push([left, "Total", "", s.equity_and_liabilities_total]);
  groups("Assets", "assets", s.assets.groups);
  rows.push(["Assets", "Total", "", s.assets.total]);
  return rows;
}
