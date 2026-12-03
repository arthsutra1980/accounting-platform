/** The P&L's vertical layout (mockup `VIEWS.pnl`), for the table and the CSV. */
import type { ProfitAndLoss, ReportAmountLedger, ReportSection } from "@/lib/api";

import type { CsvValue } from "./csv";
import { isNegative } from "./figures";

export interface PnlLine {
  key: string;
  label: string;
  /** the server's figure */
  amount: string;
  note?: string;
  total?: boolean;
  loss?: boolean;
  ledgers: ReportAmountLedger[];
}

const margin = (label: string, pct: string | null) =>
  pct === null ? undefined : `${label} ${pct}%`;

/** Empty sections are left out, except Revenue. */
export function pnlLines(p: ProfitAndLoss): PnlLine[] {
  const section = (
    key: string,
    label: string,
    s: ReportSection,
    note?: string
  ): PnlLine[] =>
    s.ledgers.length === 0 && key !== "revenue"
      ? []
      : [{ key, label, note, amount: s.total, ledgers: s.ledgers }];
  const line = (
    key: string,
    label: string,
    amount: string,
    extra: Partial<PnlLine> = {}
  ): PnlLine => ({ key, label, amount, ledgers: [], ...extra });
  const loss = isNegative(p.net_profit);

  return [
    ...section("revenue", "Revenue from sales", p.revenue, "Sales ledger credit balance"),
    ...section("direct_incomes", "Add: Direct incomes", p.direct_incomes),
    line("opening_stock", "Opening stock", p.opening_stock),
    ...section("purchases", "Add: Purchases", p.purchases),
    ...section("direct_expenses", "Add: Direct expenses", p.direct_expenses),
    line("closing_stock", "Less: Closing stock", p.closing_stock, {
      note: "Weighted-average valuation",
    }),
    line("cogs", "Cost of goods sold", p.cogs, { total: true }),
    line("gross_profit", "Gross profit", p.gross_profit, {
      total: true,
      note: margin("Gross margin", p.gross_margin_pct),
    }),
    ...section("other_incomes", "Add: Other income", p.other_incomes),
    ...section("indirect_expenses", "Less: Indirect expenses", p.indirect_expenses),
    line("net_profit", loss ? "Net loss" : "Net profit", p.net_profit, {
      total: true,
      loss,
      note: margin("Net margin", p.net_margin_pct),
    }),
  ];
}

/** Every ledger written out; amounts exactly as the API sent them. */
export function pnlRows(p: ProfitAndLoss): CsvValue[][] {
  const rows: CsvValue[][] = [["Particulars", "Ledger", "Amount"]];
  for (const l of pnlLines(p)) {
    rows.push([l.label, "", l.amount]);
    for (const g of l.ledgers) rows.push([l.label, g.name, g.amount]);
  }
  if (p.gross_margin_pct !== null)
    rows.push(["Gross margin %", "", p.gross_margin_pct]);
  if (p.net_margin_pct !== null)
    rows.push(["Net margin %", "", p.net_margin_pct]);
  return rows;
}
