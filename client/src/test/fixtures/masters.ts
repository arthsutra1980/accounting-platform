/**
 * TEST FIXTURE ONLY — plan 0011 contract (contract_version 1) shapes. The M1,
 * M2 and M7 examples are copied from the plan (ids filled in), extended with
 * the 0010 V1 figures. The client never computes these numbers.
 */
import { withGroupDefaults } from "@/test/fixtures/account-groups";
import type {
  AccountGroup,
  ChartLedger,
  ChartOfAccounts,
  LedgerStatement,
  PartiesList,
  PartyRow,
} from "@/lib/api/types";

const ledger = (over: Partial<ChartLedger>): ChartLedger => ({
  id: "l-x",
  name: "X",
  code: null,
  is_system: false,
  account_group_id: "g-x",
  group_name: "X",
  nature: "asset",
  kind: "other",
  party_id: null,
  opening_net: "0.00",
  closing_net: "0.00",
  can_rename: true,
  can_move: true,
  can_delete: true,
  ...over,
});

/** M1 example row, verbatim. */
export const M1_CASH = ledger({
  id: "l-cash",
  name: "Cash",
  code: "CASH",
  is_system: true,
  account_group_id: "g-cash",
  group_name: "Cash-in-Hand",
  nature: "asset",
  kind: "cash",
  opening_net: "50000.00",
  closing_net: "50000.00",
  can_rename: false,
  can_move: false,
  can_delete: false,
});

export const M1_HDFC = ledger({
  id: "l-hdfc",
  name: "HDFC Bank",
  account_group_id: "g-bank",
  group_name: "Bank Accounts",
  kind: "bank",
  opening_net: "20000.00",
  closing_net: "-5000.00",
  can_move: false,
  can_delete: false,
});

export const M1_ACME = ledger({
  id: "l-acme",
  name: "Acme Traders",
  account_group_id: "g-debtors",
  group_name: "Sundry Debtors",
  kind: "customer",
  party_id: "p-acme",
  opening_net: "10000.00",
  closing_net: "10000.00",
  can_rename: false,
  can_move: false,
  can_delete: false,
});

export const M1_CAPITAL = ledger({
  id: "l-capital",
  name: "Capital",
  code: "CAPITAL",
  is_system: true,
  account_group_id: "g-capital",
  group_name: "Capital Account",
  nature: "equity",
  opening_net: "-75000.00",
  closing_net: "-75000.00",
  can_rename: false,
  can_move: false,
  can_delete: false,
});

export const M1_DIFF = ledger({
  ...M1_CAPITAL,
  id: "l-diff",
  name: "Opening Balance Difference",
  code: "OPENING_DIFF",
  opening_net: "-5000.00",
  closing_net: "-5000.00",
});

export const M1_RENT = ledger({
  id: "l-rent",
  name: "Office Rent",
  account_group_id: "g-indirect",
  group_name: "Indirect Expenses",
  nature: "expense",
  kind: "expense",
  closing_net: "25000.00",
  can_move: false,
  can_delete: false,
});

/** An inbox nominal: can't be renamed or moved; deletable while unused. */
export const M1_NOMINAL = ledger({
  id: "l-pgst18",
  name: "Purchase GST 18%",
  account_group_id: "g-purchase",
  group_name: "Purchase Accounts",
  nature: "expense",
  kind: "purchase",
  can_rename: false,
  can_move: false,
  can_delete: true,
});

/** Unused, user-made: every action allowed. */
export const M1_FURNITURE = ledger({
  id: "l-furn",
  name: "Furniture & Fixtures",
  account_group_id: "g-fixed",
  group_name: "Fixed Assets",
});

export const M1_CHART: { chart: ChartOfAccounts } = {
  chart: {
    fy_id: "fy-1",
    fy_label: "FY 2026-27",
    ledgers: [
      M1_HDFC,
      M1_CASH,
      M1_FURNITURE,
      M1_ACME,
      M1_CAPITAL,
      M1_DIFF,
      M1_NOMINAL,
      M1_RENT,
    ],
    totals: {
      opening_debit: "80000.00",
      opening_credit: "80000.00",
      closing_debit: "85000.00",
      closing_credit: "85000.00",
    },
  },
};

/** C2 groups the dialogs offer (a tree: Cash-in-Hand under Current Assets). */
export const MASTER_GROUPS: AccountGroup[] = withGroupDefaults([
  { id: "g-ca", parent_id: null, name: "Current Assets", nature: "asset", is_system: true },
  { id: "g-cash", parent_id: "g-ca", name: "Cash-in-Hand", nature: "asset", is_system: true },
  { id: "g-bank", parent_id: "g-ca", name: "Bank Accounts", nature: "asset", is_system: true },
  { id: "g-debtors", parent_id: "g-ca", name: "Sundry Debtors", nature: "asset", is_system: true },
  { id: "g-fixed", parent_id: null, name: "Fixed Assets", nature: "asset", is_system: true },
  { id: "g-inv", parent_id: null, name: "Investments", nature: "asset", is_system: true },
  { id: "g-capital", parent_id: null, name: "Capital Account", nature: "equity", is_system: true },
  { id: "g-indirect", parent_id: null, name: "Indirect Expenses", nature: "expense", is_system: true },
  { id: "g-purchase", parent_id: null, name: "Purchase Accounts", nature: "expense", is_system: true },
]);

/** M2 example row, verbatim. */
export const M2_ACME: PartyRow = {
  party_id: "p-acme",
  ledger_id: "l-acme",
  name: "Acme Traders",
  gstin: null,
  state_code: "29",
  state_name: "Karnataka",
  pan: null,
  address: null,
  pincode: null,
  registration_type: "Unregistered",
  closing_net: "10000.00",
  position: "owes_us",
  can_delete: false,
};

export const M2_BETA: PartyRow = {
  ...M2_ACME,
  party_id: "p-beta",
  ledger_id: "l-beta",
  name: "Beta Retail",
  closing_net: "-2000.00",
  position: "advance_received",
  can_delete: false,
};

export const M2_STEEL: PartyRow = {
  party_id: "p-steel",
  ledger_id: "l-steel",
  name: "Steel Supplies",
  gstin: "27AAAAA0000A1Z5",
  state_code: "27",
  state_name: "Maharashtra",
  pan: "AAAAA0000A",
  address: "Pune",
  pincode: "411001",
  registration_type: "Regular",
  closing_net: "-11800.00",
  position: "we_owe",
  can_delete: false,
};

export const M2_NEW: PartyRow = {
  ...M2_STEEL,
  party_id: "p-new",
  ledger_id: "l-new",
  name: "New Vendor",
  gstin: null,
  state_code: "",
  state_name: null,
  pan: null,
  address: null,
  pincode: null,
  registration_type: "Unregistered",
  closing_net: "0.00",
  position: "settled",
  can_delete: true,
};

export const M2_PARTIES: { parties: PartiesList } = {
  parties: {
    fy_id: "fy-1",
    customers: [M2_ACME, M2_BETA],
    suppliers: [M2_NEW, M2_STEEL],
  },
};

/** M7 example, with an opening and a cancelled pair. */
export const M7_STATEMENT: { statement: LedgerStatement } = {
  statement: {
    ledger: {
      id: "l-hdfc",
      name: "HDFC Bank",
      group_name: "Bank Accounts",
      nature: "asset",
      kind: "bank",
    },
    fy_id: "fy-1",
    fy_label: "FY 2026-27",
    from: "2026-04-01",
    to: "2027-03-31",
    opening_net: "20000.00",
    rows: [
      {
        date: "2026-11-15",
        voucher_id: "v-rc",
        voucher_number: "RC0001",
        voucher_type: "Receipt",
        voucher_status: "cancelled",
        particulars: "Acme Traders",
        narration: "Receipt – Acme Traders",
        debit: "3000.00",
        credit: "0.00",
        running_net: "23000.00",
      },
      {
        date: "2026-11-20",
        voucher_id: "v-rc-x",
        voucher_number: "RC0002",
        voucher_type: "Receipt",
        voucher_status: "posted",
        particulars: "Acme Traders",
        narration: "Cancellation of RC0001",
        debit: "0.00",
        credit: "3000.00",
        running_net: "20000.00",
      },
      {
        date: "2026-12-01",
        voucher_id: "v-py",
        voucher_number: "PY0001",
        voucher_type: "Payment",
        voucher_status: "posted",
        particulars: "Office Rent",
        narration: "Payment – Office Rent",
        debit: "0.00",
        credit: "25000.00",
        running_net: "-5000.00",
      },
    ],
    total_debit: "3000.00",
    total_credit: "28000.00",
    closing_net: "-5000.00",
  },
};
