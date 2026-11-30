/** Pure helpers for the Books screens — no React, no network. */
import { paiseToDecimal, sumPaise } from "@/lib/money";
import type {
  FinancialYear,
  FinancialYearInput,
  Invoice,
  Ledger,
  ReviewedInvoice,
  TrialBalanceLine,
  Voucher,
} from "@/lib/api/types";

// ——— financial years ————————————————————————————————————————————————

/** The Indian (April–March) financial year containing an ISO date. */
export function indianFinancialYear(iso: string): FinancialYearInput | null {
  const m = /^(\d{4})-(\d{2})-\d{2}/.exec(iso);
  if (!m) return null;
  const start = Number(m[2]) >= 4 ? Number(m[1]) : Number(m[1]) - 1;
  return {
    label: `${start}-${String((start + 1) % 100).padStart(2, "0")}`,
    start_date: `${start}-04-01`,
    end_date: `${start + 1}-03-31`,
  };
}

/**
 * Years inferred from voucher `fy_id`s, newest first. The id is authoritative;
 * the label is read off the year's earliest voucher date assuming April–March.
 */
export function financialYearsFromVouchers(
  vouchers: Pick<Voucher, "fy_id" | "date">[]
): FinancialYear[] {
  const earliest = new Map<string, string>();
  for (const v of vouchers) {
    const seen = earliest.get(v.fy_id);
    if (!seen || v.date < seen) earliest.set(v.fy_id, v.date);
  }
  return [...earliest.entries()]
    .sort((a, b) => b[1].localeCompare(a[1]))
    .map(([id, date]) => ({
      id,
      label: indianFinancialYear(date)?.label ?? date,
      start_date: null,
      end_date: null,
      status: null,
    }));
}

/** The year to show first: the one containing today, else the latest. */
export function defaultFinancialYear(
  years: FinancialYear[],
  today: string
): FinancialYear | null {
  const current = years.find(
    (y) =>
      y.start_date && y.end_date && y.start_date <= today && today <= y.end_date
  );
  if (current) return current;
  return (
    [...years].sort((a, b) =>
      (b.start_date ?? b.label).localeCompare(a.start_date ?? a.label)
    )[0] ?? null
  );
}

// ——— trial balance ——————————————————————————————————————————————————

const NATURE_ORDER = ["asset", "liability", "equity", "income", "expense"];
const NATURE_LABELS: Record<string, string> = {
  asset: "Assets",
  liability: "Liabilities",
  equity: "Equity",
  income: "Income",
  expense: "Expenses",
};

export interface NatureGroup {
  nature: string;
  label: string;
  lines: TrialBalanceLine[];
  /** decimal strings; null if an amount in the group is unreadable */
  debit: string | null;
  credit: string | null;
}

const subtotal = (values: string[]) => {
  const paise = sumPaise(values);
  return paise === null ? null : paiseToDecimal(paise);
};

export function groupByNature(lines: TrialBalanceLine[]): NatureGroup[] {
  const groups = new Map<string, TrialBalanceLine[]>();
  for (const line of lines) {
    const key = line.nature.toLowerCase();
    groups.set(key, [...(groups.get(key) ?? []), line]);
  }
  const rank = (n: string) => {
    const i = NATURE_ORDER.indexOf(n);
    return i === -1 ? NATURE_ORDER.length : i;
  };
  return [...groups.entries()]
    .sort(([a], [b]) => rank(a) - rank(b) || a.localeCompare(b))
    .map(([nature, rows]) => ({
      nature,
      label: NATURE_LABELS[nature] ?? (nature || "Other"),
      lines: rows,
      debit: subtotal(rows.map((r) => r.debit)),
      credit: subtotal(rows.map((r) => r.credit)),
    }));
}

// ——— vouchers ———————————————————————————————————————————————————————

export interface VoucherTotals {
  debit: string | null;
  credit: string | null;
  /** both sides readable, equal and non-zero */
  balanced: boolean;
}

export function voucherTotals(voucher: Pick<Voucher, "lines">): VoucherTotals {
  const debit = sumPaise(voucher.lines.map((l) => l.debit));
  const credit = sumPaise(voucher.lines.map((l) => l.credit));
  return {
    debit: debit === null ? null : paiseToDecimal(debit),
    credit: credit === null ? null : paiseToDecimal(credit),
    balanced: debit !== null && debit === credit && debit !== BigInt(0),
  };
}

export const ledgerMap = (ledgers: Ledger[]) =>
  new Map(ledgers.map((l) => [l.id, l]));

/** The party on a voucher = whichever line posts to a party's ledger. */
export function partyName(
  voucher: Pick<Voucher, "lines">,
  ledgers: Map<string, Ledger>
): string | null {
  for (const line of voucher.lines) {
    const ledger = ledgers.get(line.ledger_id);
    if (ledger?.party_id) return ledger.name;
  }
  return null;
}

// ——— reviewed reading ———————————————————————————————————————————————

/** Only the printed facts; the server recomputes tax, journal and warnings. */
export function toReviewedInvoice(inv: Invoice): ReviewedInvoice {
  return {
    direction: inv.direction,
    party_name: inv.party_name,
    party_gstin: inv.party_gstin,
    party_state_code: inv.party_state_code,
    party_state: inv.party_state,
    party_address: inv.party_address,
    party_pincode: inv.party_pincode,
    party_registration_type: inv.party_registration_type,
    invoice_number: inv.invoice_number,
    invoice_date: inv.invoice_date,
    place_of_supply: inv.place_of_supply,
    place_of_supply_code: inv.place_of_supply_code,
    items: inv.items,
    taxable_total: inv.taxable_total,
    invoice_total: inv.invoice_total,
  };
}
