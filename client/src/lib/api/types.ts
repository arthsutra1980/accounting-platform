/**
 * TypeScript mirror of the backend contract (shared.models + the API schemas).
 * Kept in sync by hand for now; can be generated from the backend OpenAPI later.
 */
import type { DocumentStatus, DocumentVoucher } from "./auth-types";

export interface LineItem {
  description: string;
  hsn_sac: string;
  quantity: number | null;
  unit: string;
  rate: number | null;
  disc_pct: number | null;
  taxable_value: number | null;
  gst_rate: number | null;
  amount: number | null;
  ledger: string;
}

export interface Assumption {
  field: string;
  value: string;
  reason: string;
}

export type Severity = "error" | "warning" | "info";

export interface Exception_ {
  code: string;
  severity: Severity;
  message: string;
}

export interface TaxBreakup {
  cgst: number;
  sgst: number;
  igst: number;
  cess: number;
  round_off: number;
}

export interface JournalLine {
  ledger: string;
  debit: number;
  credit: number;
}

export interface Invoice {
  source_file: string;
  ocr_engine: string;
  raw_text: string;
  source: "invoice" | "gstr2a";
  direction: "purchase" | "sale" | "unknown";
  nature_of_transaction: "intra-state" | "inter-state" | "unknown";
  accounting_classification: string;
  entry_mode: "item" | "accounting";
  party_name: string;
  party_gstin: string;
  party_state_code: string;
  party_state: string;
  party_address: string;
  party_pincode: string;
  party_registration_type: string;
  invoice_number: string;
  invoice_date: string;
  invoice_date_display: string;
  place_of_supply: string;
  place_of_supply_code: string;
  items: LineItem[];
  taxable_total: number;
  tax: TaxBreakup;
  printed_tax: TaxBreakup | null;
  invoice_total: number;
  dominant_gst_rate: number | null;
  journal: JournalLine[];
  itc_eligible: boolean | null;
  itc_remarks: string;
  assumptions: Assumption[];
  exceptions: Exception_[];
}

export interface CompanyConfig {
  id?: number;
  name: string;
  gstin: string;
  state_code: string;
  pan: string;
  registration_type: string;
  address: string;
  pincode: string;
  stock_enabled: boolean;
  state?: string;
  country?: string;
  gstin_valid?: boolean;
  gstin_reason?: string;
  updated_at?: string;
}

export type Client = CompanyConfig & { id: number };

export interface ClientList {
  clients: Client[];
  active_id: number | null;
}

export type ReconStatus =
  | "matched"
  | "only_in_2a"
  | "only_in_books"
  | "value_mismatch";

export interface ReconLine {
  status: ReconStatus;
  party_name: string;
  party_gstin: string;
  invoice_number: string;
  invoice_date: string;
  books_taxable: number;
  books_tax: number;
  gstr2a_taxable: number;
  gstr2a_tax: number;
  taxable_diff: number;
  tax_diff: number;
  diffs: string[];
  remark: string;
}

export interface ReconSummary {
  books_count: number;
  gstr2a_count: number;
  matched: number;
  only_in_2a: number;
  only_in_books: number;
  value_mismatch: number;
  books_tax_total: number;
  gstr2a_tax_total: number;
  itc_at_risk: number;
  lines: ReconLine[];
}

export type ExportKind =
  | "masters-xlsx"
  | "vouchers-xlsx"
  | "masters-xml"
  | "vouchers-xml"
  | "recon-xlsx"
  | "recon-pdf";

// ——— documents: upload, review, bridge (plan 0005) ——————————————————

export interface UploadedDocument {
  id: string;
  filename: string;
  status: string;
  invoices: Invoice[];
  /** true when these bytes were already stored; nothing new was saved */
  duplicate: boolean;
}

/**
 * Response of /extract and /import/gstr2a (UploadResultOut), one entry per file
 * in order. Both are async: 202, and a newly stored file comes back `queued`
 * with no invoices. Poll GET /documents for the reading.
 */
export interface UploadResult {
  documents: UploadedDocument[];
}

/** One invoice of a document's reading, as the inbox shows it. */
export interface DocumentInvoice
  extends Pick<
    Invoice,
    | "direction"
    | "party_name"
    | "party_gstin"
    | "invoice_number"
    | "invoice_date"
    | "taxable_total"
    | "invoice_total"
  > {
  invoice_index: number;
  cgst: number | null;
  sgst: number | null;
  igst: number | null;
  cess: number | null;
  round_off: number | null;
  items: Pick<
    LineItem,
    | "description"
    | "hsn_sac"
    | "quantity"
    | "unit"
    | "rate"
    | "taxable_value"
    | "gst_rate"
  >[];
  /** null for non-invoice kinds, and without a GSTIN */
  party_gstin_known: boolean | null;
  /** whether bridging would create the party; null for non-invoice kinds */
  party_is_new: boolean | null;
  /**
   * M11 (plan 0011): the party on this invoice's live bridged voucher; null
   * if not bridged or no named party.
   */
  matched_party: MatchedParty | null;
}

/** M11 `matched_party` — the differs flags are decided by the server. */
export interface MatchedParty {
  party_id: string;
  name: string;
  gstin: string | null;
  /** case/space-insensitive compare with the printed party name */
  name_differs: boolean;
  /** normalised GSTIN compare; false if either is missing */
  gstin_differs: boolean;
}

/** GET /documents/{id}; PUT …/extraction returns the same shape. */
export interface DocumentDetail {
  id: string;
  filename: string;
  kind: string;
  status: DocumentStatus;
  created_at: string | null;
  confidence: number | null;
  vouchers: DocumentVoucher[];
  /** the stored reading; a failed document's holds only the error */
  extraction: { invoices?: Invoice[] } | null;
  discarded_at: string | null;
  /** queued/processing and untouched for over 30 min: it may be re-queued */
  stale: boolean;
  /** empty for a failed document */
  invoices: DocumentInvoice[];
  stock_masters: "deferred";
  /** set only for `rejected_duplicate` */
  duplicate: {
    reason: string | null;
    original_document_id: string | null;
    original_filename: string | null;
  } | null;
}

/** The printed facts a reviewer may change; an omitted field is left as stored. */
export type ReviewedInvoice = Partial<
  Pick<
    Invoice,
    | "direction"
    | "party_name"
    | "party_gstin"
    | "party_state_code"
    | "party_state"
    | "party_address"
    | "party_pincode"
    | "party_registration_type"
    | "invoice_number"
    | "invoice_date"
    | "place_of_supply"
    | "place_of_supply_code"
    | "items"
    | "taxable_total"
    | "invoice_total"
  >
>;

export interface BridgeItem {
  invoice_index: number;
  status: "created" | "existing" | "error";
  voucher_id: string | null;
  voucher_status: string | null;
  error_code: string | null;
  message: string | null;
}

// ——— accounting engine. Money is a decimal STRING (see lib/money.ts) ————

export type VoucherStatus = "draft" | "posted" | "cancelled";

export interface VoucherLine {
  id: string;
  ledger_id: string;
  line_no: number;
  debit: string;
  credit: string;
  narration: string | null;
  bill_ref: string | null;
  bill_type: string | null;
  cost_centre_id: string | null;
}

export interface Voucher {
  id: string;
  fy_id: string;
  voucher_type_id: string;
  /** assigned when posted */
  number: string | null;
  date: string;
  status: VoucherStatus;
  narration: string | null;
  source: "manual" | "extraction" | (string & {});
  source_document_id: string | null;
  source_item_key: number | null;
  cancelled_by_voucher_id: string | null;
  reverses_voucher_id: string | null;
  reversal_voucher_id: string | null;
  posted_by: string | null;
  posted_at: string | null;
  lines: VoucherLine[];
}

export interface VoucherType {
  id: string;
  name: string;
  code: string;
  nature: string;
  number_prefix: string | null;
  number_width: number;
  is_system: boolean;
}

// ——— plan 0009 contract (contract_version 1) — copied field-for-field ———

/** C1: the ledger's group nature. */
export type LedgerNature =
  | "asset"
  | "liability"
  | "equity"
  | "income"
  | "expense";

/**
 * C1 as amended by plan 0010 K11: decided server-side (group, code, party type,
 * nature — in that order). Purchase/Sales Accounts nominals are `purchase` /
 * `sales`, never `expense` / `income`.
 */
export type LedgerKind =
  | "cash"
  | "bank"
  | "customer"
  | "supplier"
  | "tax"
  | "purchase"
  | "sales"
  | "expense"
  | "income"
  | "other";

/** C1 `GET /ledgers` item. */
export interface Ledger {
  id: string;
  account_group_id: string;
  party_id: string | null;
  name: string;
  code: string | null;
  is_system: boolean;
  group_name: string;
  nature: LedgerNature;
  kind: LedgerKind;
}

/** C2 `GET /account-groups` item. */
export interface AccountGroup {
  id: string;
  parent_id: string | null;
  name: string;
  nature: LedgerNature;
  is_system: boolean;
}

/** C3 `POST /ledgers`: the kinds a user may create. */
export type CreatableLedgerKind = "bank" | "expense" | "customer" | "supplier";

/** C3 request; `kind` decides which optional fields apply. */
export interface CreateLedgerInput {
  kind: CreatableLedgerKind;
  name: string;
  /** kind=expense only; an expense-nature group (default Indirect Expenses) */
  account_group_id?: string;
  /** customer/supplier only */
  gstin?: string;
  /** customer/supplier: required when gstin is absent; 2 digits */
  state_code?: string;
}

/** C4 */
export type EntryType = "sales" | "purchase" | "receipt" | "payment";
export type PlaceOfSupply = "auto" | "intra" | "inter";
export type PayTo = "party" | "expense";
export const GST_RATES = [
  "0",
  "0.25",
  "3",
  "5",
  "12",
  "18",
  "28",
  "40",
] as const;
export type GstRate = (typeof GST_RATES)[number];

/** C4/C5 request body — the EntryIntent. Money as 2-dp strings. */
export interface EntryIntent {
  type: EntryType;
  fy_id: string;
  date: string;
  narration?: string;
  /** sales: customer · purchase: supplier · receipt: customer · payment(pay_to=party): supplier */
  party_ledger_id?: string;
  /** sales/purchase only, > 0 */
  taxable_value?: string;
  /** sales/purchase only */
  gst_rate?: GstRate;
  /** sales/purchase only; default "auto" */
  place_of_supply?: PlaceOfSupply;
  /** receipt/payment only, > 0 */
  amount?: string;
  /** receipt/payment only; a kind=cash|bank ledger */
  cash_bank_ledger_id?: string;
  /** payment only */
  pay_to?: PayTo;
  /** payment with pay_to=expense; a kind=expense ledger */
  expense_ledger_id?: string;
}

export type EntryLineRole =
  | "party"
  | "nominal"
  | "tax"
  | "round_off"
  | "cash_bank"
  | "expense";

/** One server-composed line. `will_create` ⇔ `ledger_id === null`. */
export interface EntryPreviewLine {
  ledger_id: string | null;
  ledger_name: string;
  role: EntryLineRole;
  debit: string;
  credit: string;
  will_create: boolean;
}

export interface EntryPreviewTax {
  split: "cgst_sgst" | "igst";
  cgst: string;
  sgst: string;
  igst: string;
  round_off: string;
  invoice_total: string;
}

/** K9 (plan 0010): the server's cash/bank projection for one ledger. */
export type BalanceCheckStatus = "ok" | "warn" | "block";

export interface BalanceCheck {
  ledger_id: string;
  ledger_name: string;
  kind: "cash" | "bank";
  /** posted balance (Dr − Cr, opening included) as of the voucher date */
  balance_before: string;
  balance_after: string;
  /** minimum running balance from the voucher date to the FY end */
  lowest_after: string;
  lowest_on: string;
  status: BalanceCheckStatus;
  message: string;
}

/** C4 response `preview` (+ K9 `balance_checks`). */
export interface EntryPreview {
  type: EntryType;
  voucher_type_id: string;
  voucher_type_name: string;
  date: string;
  lines: EntryPreviewLine[];
  total_debit: string;
  total_credit: string;
  balanced: boolean;
  /** null for receipt/payment */
  tax: EntryPreviewTax | null;
  note: string;
  /** K9: empty when the entry has no cash/bank line */
  balance_checks: BalanceCheck[];
}

export interface TrialBalanceLine {
  ledger_id: string;
  code: string | null;
  name: string;
  nature: string;
  debit: string;
  credit: string;
}

export interface TrialBalance {
  fy_id: string;
  as_of: string | null;
  balanced: boolean;
  total_debit: string;
  total_credit: string;
  lines: TrialBalanceLine[];
}

export interface LedgerEntry {
  id: string;
  voucher_id: string;
  ledger_id: string;
  line_no: number;
  entry_date: string;
  debit: string;
  credit: string;
  narration: string | null;
}

export interface LedgerView {
  ledger_id: string;
  code: string | null;
  name: string;
  nature: string;
  total_debit: string;
  total_credit: string;
  net: string;
  entries: LedgerEntry[];
}

export type FinancialYearStatus = "open" | "closed" | "locked";

/** `financial_year_dict` + K4's `is_earliest` and `opening`. */
export interface FinancialYear {
  id: string;
  start_date: string;
  end_date: string;
  /** e.g. "FY 2026-27" — shown as is */
  label: string;
  status: FinancialYearStatus;
  is_earliest: boolean;
  opening: { status: "none" | "posted"; voucher_id: string | null };
}

/** K3 `financial_year` / K5 response: the plain FY dict (no K4 additions). */
export type CreatedFinancialYear = Pick<
  FinancialYear,
  "id" | "start_date" | "end_date" | "label" | "status"
>;

/** K6 */
export interface FinancialPeriod {
  id: string;
  fy_id: string;
  /** 1..12 counted from the FY start */
  month: number;
  status: "open" | "locked";
  locked_by: string | null;
  locked_at: string | null;
  start_date: string;
  end_date: string;
  /** e.g. "Apr 2026" */
  label: string;
}

// ——— plan 0010 contract (contract_version 1) — copied field-for-field ———

export type RegistrationType = "Regular" | "Composition" | "Unregistered";

/** K1 `company`. */
export interface CompanyProfile {
  id: string;
  org_id: string;
  name: string;
  gstin: string;
  state_code: string;
  pan: string;
  registration_type: RegistrationType | (string & {});
  address: string;
  pincode: string;
  stock_enabled: boolean;
  fy_start: string;
  has_posted_vouchers: boolean;
}

/** K1 `books`. */
export interface BooksStatus {
  /** the company has ≥ 1 financial year */
  ready: boolean;
  current_fy_id: string | null;
  earliest_fy_id: string | null;
}

/** K1 response. */
export interface CompanyView {
  company: CompanyProfile;
  books: BooksStatus;
}

/** K2 body: any subset; only changed keys are sent. */
export type CompanyPatch = Partial<
  Pick<
    CompanyProfile,
    | "name"
    | "gstin"
    | "state_code"
    | "pan"
    | "registration_type"
    | "address"
    | "pincode"
  >
>;

/** K7 line (the difference ledger is never one of them). */
export interface OpeningLine {
  ledger_id: string;
  ledger_name: string;
  kind: LedgerKind;
  nature: LedgerNature;
  debit: string;
  credit: string;
}

/** K7 `opening` (also K8's response). */
export interface OpeningBalances {
  fy_id: string;
  editable: boolean;
  reason_not_editable: string | null;
  voucher_id: string | null;
  lines: OpeningLine[];
  total_debit: string;
  total_credit: string;
  /** what the Opening Balance Difference ledger carries; both "0.00" when balanced */
  difference: {
    ledger_id: string;
    ledger_name: string;
    debit: string;
    credit: string;
  };
}

/** K8 body: the FULL desired set (replaces). Exactly one side > 0 per line. */
export interface OpeningBalancesInput {
  lines: { ledger_id: string; debit: string; credit: string }[];
}

export interface FinancialYearInput {
  label: string;
  start_date: string;
  end_date: string;
}

export interface CancelVoucherInput {
  reason: string;
  narration?: string;
}

export interface ReverseVoucherInput {
  reversal_date: string;
  reason: string;
  narration?: string;
}

// ——— plan 0011 contract (contract_version 1) — copied field-for-field ———
// Every `*_net` is a signed 2-dp string: Dr positive, Cr negative (P4: the
// server computes them; the client only formats and filters).

/** M1 `chart.ledgers[]` item. */
export interface ChartLedger {
  id: string;
  name: string;
  code: string | null;
  is_system: boolean;
  account_group_id: string;
  group_name: string;
  nature: LedgerNature;
  kind: LedgerKind;
  party_id: string | null;
  opening_net: string;
  closing_net: string;
  can_rename: boolean;
  can_move: boolean;
  can_delete: boolean;
}

/** M1 `chart`. */
export interface ChartOfAccounts {
  fy_id: string;
  fy_label: string;
  ledgers: ChartLedger[];
  totals: {
    opening_debit: string;
    opening_credit: string;
    closing_debit: string;
    closing_credit: string;
  };
}

/** M2 `position`. */
export type PartyPosition =
  | "owes_us"
  | "advance_received"
  | "we_owe"
  | "advance_paid"
  | "settled";

/** M2 row (also the M5/M6 `party`). */
export interface PartyRow {
  party_id: string;
  ledger_id: string;
  name: string;
  gstin: string | null;
  state_code: string;
  /** null when `state_code` is empty */
  state_name: string | null;
  pan: string | null;
  address: string | null;
  pincode: string | null;
  registration_type: RegistrationType | (string & {});
  closing_net: string;
  position: PartyPosition;
  can_delete: boolean;
}

/** M2 `parties`. */
export interface PartiesList {
  fy_id: string;
  customers: PartyRow[];
  suppliers: PartyRow[];
}

/** M3 body. Kind is derived from the group, never sent. */
export interface MasterLedgerInput {
  name: string;
  account_group_id: string;
}

/** M4 body: `name` and/or `account_group_id`. */
export type MasterLedgerPatch = Partial<MasterLedgerInput>;

/** M5 body. */
export interface PartyInput {
  party_type: "customer" | "supplier";
  name: string;
  gstin?: string;
  state_code?: string;
  pan?: string;
  address?: string;
  pincode?: string;
  registration_type?: RegistrationType;
}

/** M6 body: any subset (`party_type` is refused). `gstin: ""` clears it. */
export type PartyPatch = Partial<Omit<PartyInput, "party_type">>;

/** M7 `statement.rows[]` item. */
export interface StatementRow {
  date: string;
  voucher_id: string;
  voucher_number: string;
  voucher_type: string;
  voucher_status: VoucherStatus | (string & {});
  particulars: string;
  narration: string | null;
  debit: string;
  credit: string;
  running_net: string;
}

/** M7 `statement`. */
export interface LedgerStatement {
  ledger: {
    id: string;
    name: string;
    group_name: string;
    nature: LedgerNature;
    kind: LedgerKind;
  };
  fy_id: string;
  fy_label: string;
  from: string;
  to: string;
  opening_net: string;
  rows: StatementRow[];
  total_debit: string;
  total_credit: string;
  closing_net: string;
}
