/**
 * TEST FIXTURE ONLY — plan 0009 contract (contract_version 1) shapes. The C4
 * example and the C6 worked fixtures are copied from the plan; the client never
 * computes these numbers, it only renders them.
 */
import { withGroupDefaults } from "@/test/fixtures/account-groups";
import type {
  AccountGroup,
  EntryPreview,
  FinancialYear,
  Ledger,
  LedgerKind,
  LedgerNature,
  Voucher,
} from "@/lib/api/types";

const ledger = (
  id: string,
  name: string,
  kind: LedgerKind,
  nature: LedgerNature,
  group_name: string,
  extra: Partial<Ledger> = {}
): Ledger => ({
  id,
  account_group_id: `g-${group_name}`,
  party_id: null,
  name,
  code: null,
  is_system: false,
  group_name,
  nature,
  kind,
  ...extra,
});

/** C1 example, verbatim. */
export const C1_CASH: Ledger = {
  id: "l-cash",
  account_group_id: "g-cash",
  party_id: null,
  name: "Cash",
  code: "CASH",
  is_system: true,
  group_name: "Cash-in-Hand",
  nature: "asset",
  kind: "cash",
};

export const ENTRY_LEDGERS: Ledger[] = [
  C1_CASH,
  ledger("l-hdfc", "HDFC Current A/c", "bank", "asset", "Bank Accounts"),
  ledger("l-acme", "Acme Traders", "customer", "asset", "Sundry Debtors", {
    party_id: "p-acme",
  }),
  ledger(
    "l-sun",
    "Sunrise Supplies",
    "supplier",
    "liability",
    "Sundry Creditors",
    {
      party_id: "p-sun",
    }
  ),
  ledger("l-rent", "Rent", "expense", "expense", "Indirect Expenses"),
  ledger("l-sales", "Sales GST 18%", "income", "income", "Sales Accounts"),
  ledger("l-igst", "Output IGST", "tax", "liability", "Duties & Taxes", {
    code: "OUTPUT_IGST",
    is_system: true,
  }),
];

export const ACCOUNT_GROUPS: AccountGroup[] = withGroupDefaults([
  {
    id: "g-ind",
    parent_id: null,
    name: "Indirect Expenses",
    nature: "expense",
    is_system: true,
  },
  {
    id: "g-dir",
    parent_id: null,
    name: "Direct Expenses",
    nature: "expense",
    is_system: true,
  },
  // K11 (plan 0010): expense nature, but never offered for an expense ledger
  {
    id: "g-pur",
    parent_id: null,
    name: "Purchase Accounts",
    nature: "expense",
    is_system: true,
  },
  {
    id: "g-pur-imp",
    parent_id: "g-pur",
    name: "Import Purchases",
    nature: "expense",
    is_system: false,
  },
  {
    id: "g-bank",
    parent_id: "g-ca",
    name: "Bank Accounts",
    nature: "asset",
    is_system: true,
  },
]);

export const FY: FinancialYear = {
  id: "fy-1",
  label: "FY 2026-27",
  start_date: "2026-04-01",
  end_date: "2027-03-31",
  status: "open",
  is_earliest: true,
  opening: { status: "none", voucher_id: null },
};

/** C4 response example, verbatim (ids filled in) — also C6 fixture 1. */
export const C4_RESPONSE: { preview: EntryPreview } = {
  preview: {
    type: "sales",
    voucher_type_id: "vt-sales",
    voucher_type_name: "Sales",
    date: "2026-04-30",
    lines: [
      {
        ledger_id: "l-acme",
        ledger_name: "Acme Traders",
        role: "party",
        debit: "11800.00",
        credit: "0.00",
        will_create: false,
      },
      {
        ledger_id: null,
        ledger_name: "Sales GST 18%",
        role: "nominal",
        debit: "0.00",
        credit: "10000.00",
        will_create: true,
      },
      {
        ledger_id: "l-igst",
        ledger_name: "Output IGST",
        role: "tax",
        debit: "0.00",
        credit: "1800.00",
        will_create: false,
      },
    ],
    total_debit: "11800.00",
    total_credit: "11800.00",
    balanced: true,
    tax: {
      split: "igst",
      cgst: "0.00",
      sgst: "0.00",
      igst: "1800.00",
      round_off: "0.00",
      invoice_total: "11800.00",
    },
    note: "Customer owes the full value incl. GST. Sales credited with taxable only; GST is a liability.",
    balance_checks: [],
  },
};
export const SALES_PREVIEW = C4_RESPONSE.preview;

/** C6 fixture 2: Purchase, T=999.99, r=18, intra → Dr Round Off 0.01. */
export const PURCHASE_PREVIEW: EntryPreview = {
  type: "purchase",
  voucher_type_id: "vt-purchase",
  voucher_type_name: "Purchase",
  date: "2026-04-30",
  lines: [
    {
      ledger_id: "l-pur",
      ledger_name: "Purchase GST 18%",
      role: "nominal",
      debit: "999.99",
      credit: "0.00",
      will_create: false,
    },
    {
      ledger_id: "l-icgst",
      ledger_name: "Input CGST",
      role: "tax",
      debit: "90.00",
      credit: "0.00",
      will_create: false,
    },
    {
      ledger_id: "l-isgst",
      ledger_name: "Input SGST",
      role: "tax",
      debit: "90.00",
      credit: "0.00",
      will_create: false,
    },
    {
      ledger_id: "l-ro",
      ledger_name: "Round Off",
      role: "round_off",
      debit: "0.01",
      credit: "0.00",
      will_create: false,
    },
    {
      ledger_id: "l-sun",
      ledger_name: "Sunrise Supplies",
      role: "party",
      debit: "0.00",
      credit: "1180.00",
      will_create: false,
    },
  ],
  total_debit: "1180.00",
  total_credit: "1180.00",
  balanced: true,
  tax: {
    split: "cgst_sgst",
    cgst: "90.00",
    sgst: "90.00",
    igst: "0.00",
    round_off: "0.01",
    invoice_total: "1180.00",
  },
  note: "Purchase debited with taxable; GST paid goes to Input ledgers (ITC); supplier credited with the full amount.",
  balance_checks: [],
};

/** C6 fixture 3: Sales, T=1000.00, r=0 → no tax lines. */
export const EXEMPT_SALES_PREVIEW: EntryPreview = {
  type: "sales",
  voucher_type_id: "vt-sales",
  voucher_type_name: "Sales",
  date: "2026-04-30",
  lines: [
    {
      ledger_id: "l-acme",
      ledger_name: "Acme Traders",
      role: "party",
      debit: "1000.00",
      credit: "0.00",
      will_create: false,
    },
    {
      ledger_id: "l-exempt",
      ledger_name: "Sales exempted",
      role: "nominal",
      debit: "0.00",
      credit: "1000.00",
      will_create: false,
    },
  ],
  total_debit: "1000.00",
  total_credit: "1000.00",
  balanced: true,
  tax: {
    split: "igst",
    cgst: "0.00",
    sgst: "0.00",
    igst: "0.00",
    round_off: "0.00",
    invoice_total: "1000.00",
  },
  note: "Customer owes the full value incl. GST. Sales credited with taxable only; GST is a liability.",
  balance_checks: [],
};

export const RECEIPT_PREVIEW: EntryPreview = {
  type: "receipt",
  voucher_type_id: "vt-receipt",
  voucher_type_name: "Receipt",
  date: "2026-04-30",
  lines: [
    {
      ledger_id: "l-hdfc",
      ledger_name: "HDFC Current A/c",
      role: "cash_bank",
      debit: "5000.00",
      credit: "0.00",
      will_create: false,
    },
    {
      ledger_id: "l-acme",
      ledger_name: "Acme Traders",
      role: "party",
      debit: "0.00",
      credit: "5000.00",
      will_create: false,
    },
  ],
  total_debit: "5000.00",
  total_credit: "5000.00",
  balanced: true,
  tax: null,
  note: "Bank/cash debited (asset up), customer credited (what they owe goes down). No GST on a receipt.",
  balance_checks: [],
};

export const PAYMENT_PREVIEW: EntryPreview = {
  type: "payment",
  voucher_type_id: "vt-payment",
  voucher_type_name: "Payment",
  date: "2026-04-30",
  lines: [
    {
      ledger_id: "l-rent",
      ledger_name: "Rent",
      role: "expense",
      debit: "2500.00",
      credit: "0.00",
      will_create: false,
    },
    {
      ledger_id: "l-cash",
      ledger_name: "Cash",
      role: "cash_bank",
      debit: "0.00",
      credit: "2500.00",
      will_create: false,
    },
  ],
  total_debit: "2500.00",
  total_credit: "2500.00",
  balanced: true,
  tax: null,
  note: "Payee/expense debited, bank/cash credited. GST (if any) was handled on the purchase invoice.",
  balance_checks: [],
};

/** C5 response `voucher`: the existing voucher_dict shape, status draft. */
export const ENTRY_DRAFT: Voucher = {
  id: "v-new",
  fy_id: "fy-1",
  voucher_type_id: "vt-sales",
  number: null,
  date: "2026-04-30",
  status: "draft",
  narration: "Sales – Acme Traders",
  source: "manual",
  source_document_id: null,
  source_item_key: null,
  cancelled_by_voucher_id: null,
  reverses_voucher_id: null,
  reversal_voucher_id: null,
  posted_by: null,
  posted_at: null,
  lines: [],
};
