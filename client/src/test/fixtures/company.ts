/**
 * TEST FIXTURE ONLY — plan 0010 contract (contract_version 1) shapes. The K1,
 * K6, K7 and K9 examples are copied from the plan (ids filled in); the client
 * never computes these numbers, it only renders them.
 */
import type {
  BalanceCheck,
  CompanyView,
  EntryPreview,
  FinancialPeriod,
  FinancialYear,
  Ledger,
  OpeningBalances,
} from "@/lib/api/types";

import { ENTRY_LEDGERS, PAYMENT_PREVIEW } from "./entry";

/** K1 example, verbatim. */
export const K1_COMPANY: CompanyView = {
  company: {
    id: "c1",
    org_id: "o1",
    name: "Sunrise Enterprise",
    gstin: "29AAAAA0000A1ZY",
    state_code: "29",
    pan: "AAAAA0000A",
    registration_type: "Regular",
    address: "12 MG Road, Bengaluru",
    pincode: "560001",
    stock_enabled: true,
    gst_filing_frequency: "monthly",
    fy_start: "2026-04-01",
    has_posted_vouchers: true,
  },
  books: { ready: true, current_fy_id: "fy-1", earliest_fy_id: "fy-1" },
};

export const NO_BOOKS: CompanyView = {
  ...K1_COMPANY,
  company: { ...K1_COMPANY.company, has_posted_vouchers: false },
  books: { ready: false, current_fy_id: null, earliest_fy_id: null },
};

/** K4 items: the earliest year (open, opening posted) and a closed older one. */
export const FY_OPEN: FinancialYear = {
  id: "fy-1",
  start_date: "2026-04-01",
  end_date: "2027-03-31",
  label: "FY 2026-27",
  status: "open",
  is_earliest: true,
  opening: { status: "posted", voucher_id: "v-open" },
};

export const FY_NEXT: FinancialYear = {
  id: "fy-2",
  start_date: "2027-04-01",
  end_date: "2028-03-31",
  label: "FY 2027-28",
  status: "open",
  is_earliest: false,
  opening: { status: "none", voucher_id: null },
};

export const FY_CLOSED: FinancialYear = {
  ...FY_OPEN,
  status: "closed",
};

const MONTHS = [
  "Apr 2026",
  "May 2026",
  "Jun 2026",
  "Jul 2026",
  "Aug 2026",
  "Sep 2026",
  "Oct 2026",
  "Nov 2026",
  "Dec 2026",
  "Jan 2027",
  "Feb 2027",
  "Mar 2027",
];

/** K6 example, for all 12 months (month 9 = Dec locked). */
export const K6_PERIODS: FinancialPeriod[] = MONTHS.map((label, i) => ({
  id: `p-${i + 1}`,
  fy_id: "fy-1",
  month: i + 1,
  status: i + 1 === 9 ? "locked" : "open",
  locked_by: i + 1 === 9 ? "u-1" : null,
  locked_at: i + 1 === 9 ? "2026-12-01T10:00:00+00:00" : null,
  // the server's dates; the client never derives them
  start_date: `2026-${String(((i + 3) % 12) + 1).padStart(2, "0")}-01`,
  end_date: `2026-${String(((i + 3) % 12) + 1).padStart(2, "0")}-28`,
  label,
}));

/** K7 example, verbatim (ids filled in) — difference 5,000 Cr. */
export const K7_OPENING: { opening: OpeningBalances } = {
  opening: {
    fy_id: "fy-1",
    editable: true,
    reason_not_editable: null,
    voucher_id: "v-open",
    lines: [
      {
        ledger_id: "l-cash",
        ledger_name: "Cash",
        kind: "cash",
        nature: "asset",
        debit: "50000.00",
        credit: "0.00",
      },
    ],
    total_debit: "75000.00",
    total_credit: "70000.00",
    difference: {
      ledger_id: "l-diff",
      ledger_name: "Opening Balance Difference",
      debit: "0.00",
      credit: "5000.00",
    },
  },
};

export const OPENING_LOCKED: OpeningBalances = {
  ...K7_OPENING.opening,
  editable: false,
  reason_not_editable:
    "Opening balances for this year come from closing the previous year",
};

/** K9 example, verbatim. */
export const K9_BLOCK: BalanceCheck = {
  ledger_id: "l-cash",
  ledger_name: "Cash",
  kind: "cash",
  balance_before: "1500.00",
  balance_after: "-1000.00",
  lowest_after: "-1000.00",
  lowest_on: "2026-12-01",
  status: "block",
  message:
    "Cash would go ₹1,000.00 below zero on 1-Dec-2026. Record the cash coming in first.",
};

export const BANK_WARN: BalanceCheck = {
  ledger_id: "l-hdfc",
  ledger_name: "HDFC Current A/c",
  kind: "bank",
  balance_before: "20000.00",
  balance_after: "-5000.00",
  lowest_after: "-5000.00",
  lowest_on: "2026-12-01",
  status: "warn",
  message: "HDFC Current A/c would be overdrawn by ₹5,000.00 on 1-Dec-2026.",
};

export const CASH_OK: BalanceCheck = {
  ...K9_BLOCK,
  balance_before: "50000.00",
  balance_after: "47500.00",
  lowest_after: "47500.00",
  status: "ok",
  message: "",
};

/** A payment preview carrying `check` (C4 + K9). */
export const paymentWith = (check: BalanceCheck): EntryPreview => ({
  ...PAYMENT_PREVIEW,
  balance_checks: [check],
});

/** The 0009 ledgers + Capital and the K12 difference ledger. */
export const OPENING_LEDGERS: Ledger[] = [
  ...ENTRY_LEDGERS,
  {
    id: "l-capital",
    account_group_id: "g-cap",
    party_id: null,
    name: "Capital",
    code: "CAPITAL",
    is_system: true,
    group_name: "Capital Account",
    nature: "equity",
    kind: "other",
  },
  {
    id: "l-diff",
    account_group_id: "g-cap",
    party_id: null,
    name: "Opening Balance Difference",
    code: "OPENING_DIFF",
    is_system: true,
    group_name: "Capital Account",
    nature: "equity",
    kind: "other",
  },
];
