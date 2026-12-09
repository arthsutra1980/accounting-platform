/**
 * TEST FIXTURE ONLY — plan 0014 contract (contract_version 1) shapes with the
 * plan's worked Fixture A numbers (ids filled in), plus Fixture-B variants. The
 * client never computes these numbers, it only renders them.
 */
import type {
  BalanceSheet,
  BalanceSheetGroup,
  BalanceSheetLedger,
  DayBook,
  DayBookVoucher,
  ProfitAndLoss,
  ReportSection,
} from "@/lib/api/types";

// ——— R1 —————————————————————————————————————————————————————————————

const row = (
  over: Partial<DayBookVoucher> &
    Pick<DayBookVoucher, "id" | "number" | "date" | "amount">
): DayBookVoucher => ({
  type_code: "SALES",
  type_name: "Sales",
  status: "posted",
  role: "normal",
  party: "Acme Traders",
  parties: 1,
  narration: null,
  reversed_by: null,
  reverses: null,
  cancelled_by: null,
  ...over,
});

const OB0001 = row({
  id: "v-ob1",
  number: "OB0001",
  date: "2026-04-01",
  type_code: "OPENING_BALANCE",
  type_name: "Opening Balance",
  party: null,
  parties: 0,
  narration: "Opening balances",
  amount: "90000.00",
});
const P0001 = row({
  id: "v-p1",
  number: "P0001",
  date: "2026-11-05",
  type_code: "PURCHASE",
  type_name: "Purchase",
  party: "Bharat Components",
  invoice_no: "AT/001",
  party_gstin: "21ABCDE1234F1Z5",
  amount: "224200.00",
});
const S0001 = row({
  id: "v-s1",
  number: "S0001",
  date: "2026-11-10",
  narration: "18 × LED Monitor 24in",
  invoice_no: "S0001", // a sale with no external no. shows our own number
  amount: "254880.00",
});
const S0002 = row({
  id: "v-s2",
  number: "S0002",
  date: "2026-11-15",
  status: "cancelled",
  role: "cancelled",
  amount: "212400.00",
  cancelled_by: "v-s3",
});
const S0003 = row({
  id: "v-s3",
  number: "S0003",
  date: "2026-11-15",
  role: "cancel_contra",
  narration: "Cancellation of S0002",
  amount: "212400.00",
});

const dayBook = (over: Partial<DayBook>): DayBook => ({
  fy_id: "fy-1",
  from: "2026-04-01",
  to: "2027-03-31",
  q: null,
  include_cancelled: true,
  page: 1,
  page_size: 100,
  count: 0,
  total: "0.00",
  vouchers: [],
  ...over,
});

export const R1_DAY_BOOK = dayBook({
  count: 5,
  total: "993880.00",
  vouchers: [OB0001, P0001, S0001, S0002, S0003],
});

/** `include_cancelled=false` */
export const R1_NO_CANCELLED = dayBook({
  include_cancelled: false,
  count: 3,
  total: "569080.00",
  vouchers: [OB0001, P0001, S0001],
});

export const R1_EMPTY = dayBook({ q: "%" });

/** Fixture B: P0001 reversed on 3-Dec → P0002 (both stay in the books). */
export const R1_REVERSAL = dayBook({
  include_cancelled: false,
  count: 2,
  total: "448400.00",
  vouchers: [
    { ...P0001, reversed_by: "v-p2" },
    row({
      id: "v-p2",
      number: "P0002",
      date: "2026-12-03",
      type_code: "PURCHASE",
      type_name: "Purchase",
      role: "reversal",
      party: null,
      parties: 2,
      amount: "224200.00",
      reverses: "v-p1",
    }),
  ],
});

// ——— R2 —————————————————————————————————————————————————————————————

const NONE: ReportSection = { total: "0.00", ledgers: [] };
const section = (
  total: string,
  ledger_id: string,
  name: string
): ReportSection => ({
  total,
  ledgers: [{ ledger_id, name, code: null, amount: total }],
});

export const R2_PNL: ProfitAndLoss = {
  fy_id: "fy-1",
  from: "2026-04-01",
  to: "2027-03-31",
  revenue: section("216000.00", "l-sales18", "Sales GST 18%"),
  direct_incomes: NONE,
  opening_stock: "90000.00",
  purchases: section("190000.00", "l-pur18", "Purchase GST 18%"),
  direct_expenses: NONE,
  closing_stock: "112000.00",
  cogs: "168000.00",
  gross_profit: "48000.00",
  other_incomes: NONE,
  indirect_expenses: NONE,
  net_profit: "48000.00",
  gross_margin_pct: "22.22",
  net_margin_pct: "22.22",
  stock_tracking: true,
  stock_not_counted: [],
};

// ——— R3 —————————————————————————————————————————————————————————————

const bsLedger = (
  ledger_id: string,
  name: string,
  amount: string,
  over: Partial<BalanceSheetLedger> = {}
): BalanceSheetLedger => ({
  ledger_id,
  name,
  code: null,
  amount,
  is_party: false,
  source: "journal",
  ...over,
});

const group = (
  group_id: string,
  name: string,
  amount: string,
  over: Partial<BalanceSheetGroup> = {}
): BalanceSheetGroup => ({
  group_id,
  name,
  moved: false,
  amount,
  party_total: "0.00",
  ledgers: [],
  children: [],
  ...over,
});

const acme = bsLedger("l-acme", "Acme Traders", "254880.00", {
  is_party: true,
});
const stockInHand = group("g-stock", "Stock-in-Hand", "112000.00", {
  ledgers: [
    bsLedger("l-stock", "Stock-in-Hand", "112000.00", {
      code: "STOCK_IN_HAND",
      source: "stock_items",
    }),
  ],
});
/** input GST (a debit balance) moved from Duties & Taxes to the assets side */
const inputGst = group("g-duties", "Duties & Taxes", "34200.00", {
  moved: true,
  ledgers: [
    bsLedger("l-icgst", "Input CGST", "17100.00", { code: "INPUT_CGST" }),
    bsLedger("l-isgst", "Input SGST", "17100.00", { code: "INPUT_SGST" }),
  ],
});
const currentLiabilities = group(
  "g-curliab",
  "Current Liabilities",
  "263080.00",
  {
    party_total: "224200.00",
    ledgers: [
      bsLedger("l-bharat", "Bharat Components", "224200.00", {
        is_party: true,
      }),
    ],
    children: [
      group("g-duties", "Duties & Taxes", "38880.00", {
        ledgers: [
          bsLedger("l-ocgst", "Output CGST", "19440.00", {
            code: "OUTPUT_CGST",
          }),
          bsLedger("l-osgst", "Output SGST", "19440.00", {
            code: "OUTPUT_SGST",
          }),
        ],
      }),
    ],
  }
);
const capital = group("g-capital", "Capital Account", "90000.00", {
  ledgers: [
    bsLedger("l-opdiff", "Opening Balance Difference", "90000.00", {
      code: "OPENING_DIFF",
    }),
  ],
});

export const R3_BALANCE_SHEET: BalanceSheet = {
  fy_id: "fy-1",
  as_of: "2027-03-31",
  assets: {
    total: "401080.00",
    groups: [
      group("g-curassets", "Current Assets", "366880.00", {
        party_total: "254880.00",
        ledgers: [acme],
        children: [stockInHand],
      }),
      inputGst,
    ],
  },
  liabilities: { total: "263080.00", groups: [currentLiabilities] },
  equity: { total: "90000.00", groups: [capital] },
  current_profit: "48000.00",
  closing_stock: "112000.00",
  equity_and_liabilities_total: "401080.00",
  balanced: true,
  difference: "0.00",
  opening_difference: "90000.00",
  stock_tracking: true,
  stock_not_counted: [],
};

/**
 * Fixture-B variant: A + ₹10,000 indirect expense paid from a bank ledger with
 * no balance. The overdraft sits under Liabilities in a moved "Bank Accounts".
 */
export const R3_OVERDRAFT: BalanceSheet = {
  ...R3_BALANCE_SHEET,
  liabilities: {
    total: "273080.00",
    groups: [
      currentLiabilities,
      group("g-bank", "Bank Accounts", "10000.00", {
        moved: true,
        ledgers: [bsLedger("l-hdfc", "HDFC Bank", "10000.00")],
      }),
    ],
  },
  current_profit: "38000.00",
};

/**
 * Fixture-B variant: the overdraft plus a ₹25,000 cash receipt from a customer
 * with no sale, whose party ledger moves to Liabilities.
 */
export const R3_MOVED: BalanceSheet = {
  ...R3_OVERDRAFT,
  assets: {
    total: "426080.00",
    groups: [
      group("g-curassets", "Current Assets", "391880.00", {
        party_total: "254880.00",
        ledgers: [acme],
        children: [
          group("g-cash", "Cash-in-Hand", "25000.00", {
            ledgers: [
              bsLedger("l-cash", "Cash", "25000.00", { code: "CASH" }),
            ],
          }),
          stockInHand,
        ],
      }),
      inputGst,
    ],
  },
  liabilities: {
    total: "298080.00",
    groups: [
      ...R3_OVERDRAFT.liabilities.groups,
      group("g-curassets", "Current Assets", "25000.00", {
        moved: true,
        party_total: "25000.00",
        ledgers: [
          bsLedger("l-zen", "Zen Retail", "25000.00", { is_party: true }),
        ],
      }),
    ],
  },
  equity_and_liabilities_total: "426080.00",
};
