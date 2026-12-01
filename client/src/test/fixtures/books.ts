/**
 * TEST FIXTURE ONLY — a balanced worked example in the engine's exact response
 * shapes (intra-state purchase, GST 18% = CGST 9% + SGST 9%). No screen reads it.
 */
import type { Ledger, TrialBalance, Voucher } from "@/lib/api/types";

const ledger = (id: string, name: string, party = false): Ledger => ({
  id,
  name,
  code: null,
  account_group_id: "g1",
  party_id: party ? `party-${id}` : null,
  is_system: !party,
  group_name: party ? "Sundry Creditors" : "Purchase Accounts",
  nature: party ? "liability" : "expense",
  kind: party ? "supplier" : "expense",
});

export const LEDGERS: Ledger[] = [
  ledger("l-pur", "Purchase GST 18%"),
  ledger("l-cgst", "Input CGST"),
  ledger("l-sgst", "Input SGST"),
  ledger("l-acme", "Acme Supplies Pvt Ltd", true),
];

const line = (
  line_no: number,
  ledger_id: string,
  debit: string,
  credit: string
) => ({
  id: `line-${line_no}`,
  ledger_id,
  line_no,
  debit,
  credit,
  narration: null,
  bill_ref: null,
  bill_type: null,
  cost_centre_id: null,
});

export const VOUCHER: Voucher = {
  id: "v-1",
  fy_id: "fy-1",
  voucher_type_id: "vt-pur",
  number: "PUR/2026-27/0001",
  date: "2026-04-08",
  status: "posted",
  narration: "Extraction draft — purchase invoice INV-2042",
  source: "extraction",
  source_document_id: "doc-1",
  source_item_key: 0,
  cancelled_by_voucher_id: null,
  reverses_voucher_id: null,
  reversal_voucher_id: null,
  posted_by: "u-1",
  posted_at: "2026-04-09T10:00:00+00:00",
  lines: [
    line(1, "l-pur", "50000.00", "0.00"),
    line(2, "l-cgst", "4500.00", "0.00"),
    line(3, "l-sgst", "4500.00", "0.00"),
    line(4, "l-acme", "0.00", "59000.00"),
  ],
};

const tbLine = (
  ledger_id: string,
  name: string,
  nature: string,
  debit: string,
  credit: string
) => ({ ledger_id, code: null, name, nature, debit, credit });

export const TRIAL_BALANCE: TrialBalance = {
  fy_id: "fy-1",
  as_of: null,
  balanced: true,
  total_debit: "59000.00",
  total_credit: "59000.00",
  lines: [
    tbLine("l-acme", "Acme Supplies Pvt Ltd", "liability", "0.00", "59000.00"),
    tbLine("l-cgst", "Input CGST", "asset", "4500.00", "0.00"),
    tbLine("l-sgst", "Input SGST", "asset", "4500.00", "0.00"),
    tbLine("l-pur", "Purchase GST 18%", "expense", "50000.00", "0.00"),
  ],
};
