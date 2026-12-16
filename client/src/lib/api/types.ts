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
  /** every valid GSTIN printed on the invoice (plan 0015); absent on older readings */
  printed_gstins?: string[];
  /** how `direction` was decided (plan 0015, ADR-0034); only the server sets it */
  direction_source?: "gstin" | "reviewer" | "fallback";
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

export type ExportKind =
  | "masters-xlsx"
  | "vouchers-xlsx"
  | "masters-xml"
  | "vouchers-xml";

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
 * Response of /extract (UploadResultOut), one entry per file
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
  /**
   * Plan 0015: another company of the org whose GSTIN is on the invoice. Only
   * non-null on an invoice flagged COMPANY_NOT_ON_INVOICE.
   */
  matching_company?: { id: string; name: string } | null;
  cgst: number | null;
  sgst: number | null;
  igst: number | null;
  cess: number | null;
  round_off: number | null;
  items: (Pick<
    LineItem,
    | "description"
    | "hsn_sac"
    | "quantity"
    | "unit"
    | "rate"
    | "taxable_value"
    | "gst_rate"
  > & {
    /** plan 0012b T1: absent on older payloads and non-invoice kinds */
    stock?: LineStock | null;
  })[];
  /** plan 0012b T1: the party the bridge would use; null → it would create one */
  party_id?: string | null;
  /** plan 0012b T1: a live (not cancelled) draft exists for this invoice */
  has_live_draft?: boolean;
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

/** plan 0021 AC2: what is known about the stored original file. */
export interface DocumentOriginal {
  state: "stored" | "none" | "deleted";
  content_type: "application/pdf" | "image/png" | "image/jpeg" | null;
  byte_size: number | null;
  retention_class: "books" | "short" | null;
  /** YYYY-MM-DD */
  retain_until: string | null;
  deleted_at: string | null;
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
  /** plan 0021 AC2; absent from an older server — read as state "none" */
  original?: DocumentOriginal;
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
  /** S8 (plan 0012): `[]` when none (optional: absent from a pre-0012 server) */
  items?: VoucherItemLine[];
  /** Plan 0018 A-C4 (all optional: absent from a pre-0018 server). */
  /** purchase: the supplier's invoice no. */
  party_invoice_no?: string | null;
  /** purchase: the supplier's invoice date (ISO) */
  party_invoice_date?: string | null;
  /** sales: invoice no. printed by another billing system */
  external_invoice_no?: string | null;
  /** state code, or null */
  place_of_supply?: string | null;
  /** counter-party GSTIN snapshot; null for unregistered */
  party_gstin?: string | null;
  /** null for non-GST types */
  gst_detail_status?: GstDetailStatus | null;
  gst_lines?: GstLine[];
  /** shown invoice no.: purchase → supplier's; sales → external, else our number */
  invoice_no?: string | null;
  /** Plan 0018 B-C6 — a credit/debit note: the invoice it is against */
  against_voucher_id?: string | null;
  against_voucher_number?: string | null;
  /** the original's invoice no./date (or what was typed when not linked) */
  original_invoice_no?: string | null;
  original_invoice_date?: string | null;
  note_reason?: NoteReason | null;
  /** B-C6 — a posted Sales/Purchase: its live notes and what is still left */
  notes?: VoucherNote[];
  note_balance?: NoteBalance | null;
  /** Plan 0018 E-C5: inward reverse charge (purchase / its debit note) */
  reverse_charge?: boolean;
}

export type GstDetailStatus = "complete" | "incomplete";

/** Plan 0018 A-C4: one row per (rate, HSN). Money / qty as decimal strings. */
export interface GstLine {
  line_no: number;
  hsn_sac: string | null;
  gst_rate: string;
  taxable_value: string;
  igst: string;
  cgst: string;
  sgst: string;
  cess: string;
  qty: string | null;
  uqc: string | null;
}

/** Plan 0018 A-C2 body: only the keys sent change; `""` clears. Drafts only. */
export interface VoucherInvoiceEdit {
  party_invoice_no?: string;
  party_invoice_date?: string;
  external_invoice_no?: string;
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
  /** plan 0012 K11: the Stock-in-Hand ledger; never offered by pickers */
  | "stock"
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

/** C2 `GET /account-groups` item, with plan 0015 G1's additive fields. */
export interface AccountGroup {
  id: string;
  parent_id: string | null;
  name: string;
  nature: LedgerNature;
  is_system: boolean;
  /** direct ledgers */
  ledger_count: number;
  /** direct sub-groups */
  child_count: number;
  /** any ledger in its subtree has ledger entries (blocks a move) */
  used: boolean;
  /** Cash-in-Hand, Bank Accounts, Stock-in-Hand: no sub-groups */
  locked_children: boolean;
}

/** G2 body (`nature` is always the parent's: never sent). */
export interface AccountGroupInput {
  name: string;
  parent_id: string;
}

/** G3 body: changed keys only. */
export type AccountGroupPatch = Partial<AccountGroupInput>;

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
  /** Plan 0018 E-C4: supplier only */
  reverse_charge_default?: boolean;
}

/** C4 */
export type EntryType =
  | "sales"
  | "purchase"
  | "receipt"
  | "payment"
  /** plan 0018 B-C3 */
  | "credit_note"
  | "debit_note";
/** plan 0018 B-C3 `note_reason` */
export type NoteReason = "return" | "price_change" | "other";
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
  /**
   * S5 (plan 0012): sales/purchase "With items" — sent INSTEAD OF
   * `taxable_value` + `gst_rate` (both → 422). 1–100 lines.
   */
  items?: EntryItemInput[];
  /** Plan 0018 A-C1 — purchase: the supplier's invoice no. (1–32 chars) */
  party_invoice_no?: string;
  /** purchase: the supplier's invoice date (ISO, ≤ `date`) */
  party_invoice_date?: string;
  /** sales: invoice no. printed by another billing system (optional) */
  external_invoice_no?: string;
  /** Plan 0018 B-C3 (credit/debit note): the posted Sales/Purchase it is against */
  against_voucher_id?: string;
  /** B-C3: required when `against_voucher_id` is absent */
  original_invoice_no?: string;
  original_invoice_date?: string;
  /** B-C3: required for a note */
  note_reason?: NoteReason;
  /**
   * Plan 0018 E-C3 — purchase: omitted → the supplier's
   * `reverse_charge_default`. Debit note: never sent (follows the original).
   */
  reverse_charge?: boolean;
  /** E-C3 — money-only sales/purchase/notes: ad-valorem cess %, 0–400 */
  cess_rate?: string;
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
  /** Plan 0018 E-C3: under RCM `invoice_total` is the taxable value only */
  reverse_charge?: boolean;
  /** E-C3: total cess on the entry */
  cess?: string;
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
  /** S5: `[]` for amount-only entries (optional: absent from a pre-0012 server) */
  items?: EntryPreviewItem[];
  /** S5: one row per distinct item on a sales entry; `[]` otherwise */
  stock_checks?: StockCheck[];
  /** Plan 0018 A-C1: null for receipt/payment (absent from a pre-0018 server) */
  gst?: EntryGst | null;
  /** Plan 0018 A-C1: notes such as "Supplier invoice no. is required to post" */
  gst_warnings?: string[];
  /** Plan 0018 B-C3: what is still creditable/debitable on the original (when one is given) */
  note_balance?: NoteBalance | null;
}

/** Plan 0018 B-C6: what is still creditable/debitable on an invoice. */
export interface NoteBalance {
  by_rate: {
    gst_rate: string;
    taxable: string;
    igst: string;
    cgst: string;
    sgst: string;
  }[];
  items: { stock_item_id: string; name: string; qty: string }[];
}

/** Plan 0018 B-C6: one note listed on its original invoice. */
export interface VoucherNote {
  id: string;
  number: string | null;
  type: string;
  date: string;
  status: VoucherStatus;
  taxable: string;
  tax: string;
}

export interface EntryGst {
  /** Plan 0018 E-C3 */
  reverse_charge?: boolean;
  place_of_supply: string | null;
  place_of_supply_name: string | null;
  party_gstin: string | null;
  lines: GstLine[];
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
export type GstFilingFrequency = "monthly" | "quarterly";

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
  /** plan 0018 C-C1: how the GST page offers periods */
  gst_filing_frequency: GstFilingFrequency;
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
    | "stock_enabled"
    | "gst_filing_frequency"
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
  /**
   * S8 (plan 0012): "stock_items" = the Stock-in-Hand line, set from stock
   * items — shown read-only, never sent in K8.
   */
  source?: "manual" | "stock_items";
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
  /** Plan 0018 E-C4: suppliers — purchases are usually under reverse charge */
  reverse_charge_default?: boolean;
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
  /** Plan 0018 E-C4: suppliers only (ignored for customers) */
  reverse_charge_default?: boolean;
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

// ——— plan 0012 contract (contract_version 1) — copied field-for-field ———
// Money 2-dp strings, qty 3-dp strings ("12.000"), rate/avg 4-dp strings, GST
// rate normalised ("18", "0.25"). P4: every figure comes from the server.

/** S1 `status`. */
export type StockStatus = "ok" | "low" | "negative";

/** S1 `stock.items[]` (also the S2/S3 `item`). */
export interface StockItemRow {
  id: string;
  name: string;
  unit: string;
  hsn_sac: string | null;
  gst_rate: string;
  reorder_level: string | null;
  open_qty: string;
  open_value: string;
  pur_qty: string;
  pur_value: string;
  sold_qty: string;
  close_qty: string;
  /** null when nothing is available (avail_qty ≤ 0) */
  avg_cost: string | null;
  close_value: string;
  status: StockStatus | (string & {});
  can_edit_unit: boolean;
  can_delete: boolean;
  /** plan 0015: the item's stock group, if any */
  group_id: string | null;
  group_name: string | null;
  /** Plan 0018 E-C4: ad-valorem cess %; null = no cess */
  cess_rate?: string | null;
}

/** S1 `stock`. */
export interface StockList {
  fy_id: string;
  fy_label: string;
  as_of: string;
  units: string[];
  items: StockItemRow[];
  totals: { open_value: string; pur_value: string; close_value: string };
  negative_count: number;
}

/** S2 body. */
export interface StockItemInput {
  name: string;
  gst_rate: string;
  unit?: string;
  /**
   * With a `group_id`, an absent key is copied from the group (plan 0015
   * D-B1), so "no HSN" is sent as an explicit null.
   */
  hsn_sac?: string | null;
  reorder_level?: string;
  group_id?: string;
  /** Plan 0018 E-C4: 0–400; null = no cess */
  cess_rate?: string | null;
}

/** S3 body: changed keys only (`hsn_sac`/`reorder_level` null clears). */
export type StockItemPatch = Partial<{
  name: string;
  gst_rate: string;
  unit: string;
  hsn_sac: string | null;
  reorder_level: string | null;
  group_id: string | null;
  cess_rate: string | null;
}>;

/** SG1 row (plan 0015); counts are direct. */
export interface StockGroup {
  id: string;
  parent_id: string | null;
  name: string;
  hsn_sac: string | null;
  gst_rate: string | null;
  /** Plan 0018 E-C4 */
  cess_rate?: string | null;
  item_count: number;
  child_count: number;
}

/** SG2 body: blanks left out. */
export interface StockGroupInput {
  name: string;
  parent_id?: string;
  hsn_sac?: string;
  gst_rate?: string;
  /** Plan 0018 E-C4 */
  cess_rate?: string;
}

/** SG3 body: changed keys only; null clears a default (or the parent). */
export type StockGroupPatch = Partial<{
  name: string;
  parent_id: string | null;
  hsn_sac: string | null;
  gst_rate: string | null;
  cess_rate: string | null;
}>;

/** S5 intent `items[]`. */
export interface EntryItemInput {
  stock_item_id: string;
  qty: string;
  rate: string;
  /** default = the item's */
  gst_rate?: string;
  /** Plan 0018 E-C3: default = the item's (on a note: the original's) */
  cess_rate?: string;
}

/** S5 preview `items[]`. */
export interface EntryPreviewItem {
  line_no: number;
  stock_item_id: string;
  name: string;
  unit: string;
  qty: string;
  rate: string;
  taxable_value: string;
  gst_rate: string;
  cgst: string;
  sgst: string;
  igst: string;
}

/** S5 preview `stock_checks[]` — a warning, never a block. */
export interface StockCheck {
  stock_item_id: string;
  name: string;
  qty_before: string;
  qty_after: string;
  status: "ok" | "warn";
  message: string;
}

/** S6 `opening_stock.lines[]`. */
export interface OpeningStockLine {
  stock_item_id: string;
  name: string;
  unit: string;
  qty: string;
  value: string;
  rate: string;
}

/** S6 `opening_stock` (GET and PUT response). */
export interface OpeningStock {
  fy_id: string;
  fy_label: string;
  editable: boolean;
  reason_not_editable: string | null;
  lines: OpeningStockLine[];
  total_value: string;
}

/** S6 PUT body: the FULL set (`[]` removes all). */
export interface OpeningStockInput {
  lines: { stock_item_id: string; qty: string; value: string }[];
}

/** S7 `movements.rows[]`. */
export interface StockMovementRow {
  date: string;
  voucher_id: string;
  voucher_number: string;
  voucher_type: string;
  party: string | null;
  qty_in: string;
  qty_out: string;
  value: string;
  is_contra: boolean;
  balance_qty: string;
}

/** S7 `movements`. */
export interface StockMovements {
  item: { id: string; name: string; unit: string };
  fy_id: string;
  from: string;
  to: string;
  opening_qty: string;
  rows: StockMovementRow[];
  closing_qty: string;
}

/** S8 `voucher_dict.items[]`. */
export interface VoucherItemLine {
  line_no: number;
  stock_item_id: string;
  name: string;
  qty: string;
  unit: string;
  rate: string;
  value: string;
  /** null on opening item lines */
  gst_rate: string | null;
  is_contra: boolean;
}

/** S8 `POST /financial-years/{id}/close` → `stock`. */
export interface FyCloseStock {
  carried_value: string;
  retained_earnings_adjustment: string;
  not_carried: { stock_item_id: string; name: string; close_qty: string }[];
}

/** `POST /financial-years/{id}/close` response (S8 adds `stock`). */
export interface FyCloseResult {
  opening_voucher: Voucher | null;
  /** absent from a pre-0012 server */
  stock?: FyCloseStock;
}

// ——— inbox stock items (plan 0012b, ADR-0031; contract_version 1) ————————

export type LineStockStatus =
  | "matched"
  | "needs_item"
  | "needs_unit"
  | "needs_qty"
  | "not_stock";
export type LineStockVia =
  | "mapping_party"
  | "mapping"
  | "name"
  | "sac"
  | "disabled";

/** T1 `invoices[].items[].stock` — every field is the server's decision. */
export interface LineStock {
  status: LineStockStatus;
  /** null for `needs_item` */
  via: LineStockVia | null;
  description_key: string;
  stock_item_id: string | null;
  stock_item_name: string | null;
  stock_item_unit: string | null;
  mapping_id: string | null;
  mapping_party_id: string | null;
  can_add_mapping: boolean;
  can_change_mapping: boolean;
  message: string | null;
}

/** T3 body — all four keys are required. */
export interface StockMappingInput {
  description: string;
  /** null = "not a stock item" */
  stock_item_id: string | null;
  /** null = company-wide */
  party_id: string | null;
  document_id: string | null;
}

/** T5 row (also in T3/T6 responses). */
export interface StockMapping {
  id: string;
  description_key: string;
  party_id: string | null;
  party_name: string | null;
  stock_item_id: string | null;
  stock_item_name: string | null;
  updated_at: string;
  updated_by_name: string | null;
  created_by_name: string | null;
  source_document_id: string | null;
}

/** T3 response. */
export interface StockMappingResult {
  mapping: StockMapping;
  replaced: StockMapping | null;
}

/** T5 query. */
export interface StockMappingsQuery {
  stockItemId?: string | null;
  notStock?: boolean;
  partyId?: string | null;
}

/** T6 body: the optional keys are left out when not chosen. */
export interface StockItemFromLineInput {
  description_key: string;
  party_scoped: boolean;
  name?: string;
  unit?: string;
  hsn_sac?: string;
  gst_rate?: string;
}

/** T6 response. */
export interface StockItemFromLine {
  item: StockItemRow;
  mapping: StockMapping;
}

// ——— Reports (plan 0014 contract_version 1: R1–R3) ———————————————————
// Money is a 2-dp decimal string and every total is the server's; the client
// never adds money. Percentages are 2-dp strings or null.

export type DayBookRole = "normal" | "cancelled" | "cancel_contra" | "reversal";

export interface DayBookVoucher {
  id: string;
  /** null when the voucher has no number */
  number: string | null;
  date: string;
  type_code: string;
  type_name: string;
  status: VoucherStatus;
  role: DayBookRole;
  /** the party's name when `parties == 1`, else null */
  party: string | null;
  /** distinct party ledgers on the journal lines */
  parties: number;
  narration: string | null;
  /** Σ journal debit */
  amount: string;
  /** plan 0018 A-C5: shown invoice no. (purchase: supplier's) */
  invoice_no?: string | null;
  party_gstin?: string | null;
  /** voucher ids */
  reversed_by: string | null;
  reverses: string | null;
  cancelled_by: string | null;
}

/** R1: one page; `count` and `total` cover the whole filtered set. */
export interface DayBook {
  fy_id: string;
  from: string;
  to: string;
  q: string | null;
  include_cancelled: boolean;
  page: number;
  page_size: number;
  count: number;
  total: string;
  vouchers: DayBookVoucher[];
}

export interface ReportAmountLedger {
  ledger_id: string;
  name: string;
  code: string | null;
  amount: string;
}

export interface ReportSection {
  total: string;
  ledgers: ReportAmountLedger[];
}

export interface StockNotCounted {
  stock_item_id: string;
  name: string;
  close_qty: string;
}

/** R2 */
export interface ProfitAndLoss {
  fy_id: string;
  from: string;
  to: string;
  revenue: ReportSection;
  direct_incomes: ReportSection;
  opening_stock: string;
  purchases: ReportSection;
  direct_expenses: ReportSection;
  closing_stock: string;
  cogs: string;
  gross_profit: string;
  other_incomes: ReportSection;
  indirect_expenses: ReportSection;
  net_profit: string;
  gross_margin_pct: string | null;
  net_margin_pct: string | null;
  stock_tracking: boolean;
  stock_not_counted: StockNotCounted[];
}

export interface BalanceSheetLedger extends ReportAmountLedger {
  is_party: boolean;
  /** `stock_items`: the Stock-in-Hand line, valued from stock items */
  source: "journal" | "stock_items";
}

export interface BalanceSheetGroup {
  group_id: string;
  name: string;
  /** holds ledgers moved here from the other side (negative balances) */
  moved: boolean;
  /** includes `children` */
  amount: string;
  /** Σ of this group's `is_party` ledgers */
  party_total: string;
  ledgers: BalanceSheetLedger[];
  /** at most one level */
  children: BalanceSheetGroup[];
}

export interface BalanceSheetSide {
  total: string;
  groups: BalanceSheetGroup[];
}

/** R3 */
export interface BalanceSheet {
  fy_id: string;
  as_of: string;
  assets: BalanceSheetSide;
  liabilities: BalanceSheetSide;
  equity: BalanceSheetSide;
  current_profit: string;
  closing_stock: string;
  equity_and_liabilities_total: string;
  balanced: boolean;
  difference: string;
  opening_difference: string;
  stock_tracking: boolean;
  stock_not_counted: StockNotCounted[];
}
