/**
 * Guided manual entry (plan 0009, ADR-0027). The client only assembles the
 * *intent* the user typed; the server composes the Dr/Cr lines, GST and
 * round-off (`/entries/preview`) and creates the draft (`/entries`). Nothing
 * here does tax or Dr/Cr arithmetic — amounts are passed through as text.
 */
import * as api from "@/lib/api";
import { ApiError } from "@/lib/api/errors";
import type {
  CreateLedgerInput,
  EntryIntent,
  EntryPreview,
  EntryType,
  FinancialYear,
  GstRate,
  Ledger,
  NoteReason,
  LedgerKind,
  PayTo,
  PartyRow,
  PlaceOfSupply,
  Voucher,
} from "@/lib/api/types";
import type { Role } from "@/lib/api/auth-types";
import { can } from "@/lib/auth/permissions";
import { postWithReason } from "@/lib/bridge";
import { CESS_PROBLEM, isCessRate, isQty, isRate } from "@/lib/stock";

export const ENTRY_TYPES: { type: EntryType; label: string }[] = [
  { type: "sales", label: "Sales" },
  { type: "purchase", label: "Purchase" },
  { type: "receipt", label: "Receipt" },
  { type: "payment", label: "Payment" },
];

/** Plan 0018 B4: the Credit / Debit note tabs (full-page New entry only). */
export const NOTE_ENTRY_TYPES: { type: EntryType; label: string }[] = [
  { type: "credit_note", label: "Credit note" },
  { type: "debit_note", label: "Debit note" },
];
export const isNoteType = (t: EntryType) =>
  t === "credit_note" || t === "debit_note";

export const NOTE_REASONS: { value: NoteReason; label: string }[] = [
  { value: "return", label: "Return" },
  { value: "price_change", label: "Price change" },
  { value: "other", label: "Other" },
];

/** Sales/Purchase: one taxable value, or item lines (S5, plan 0012). */
export type EntryMode = "amount" | "items";

/** One "With items" row — raw text, as typed. */
export interface EntryItemRow {
  key: string;
  stockItemId: string;
  qty: string;
  rate: string;
  gstRate: string;
  /** plan 0018 E-C3: "" = the item's (or the original invoice's) */
  cessRate: string;
}

let itemSeq = 0;
export const newEntryItemRow = (
  over: Partial<Omit<EntryItemRow, "key">> = {}
): EntryItemRow => ({
  key: `ei-${++itemSeq}`,
  stockItemId: "",
  qty: "",
  rate: "",
  gstRate: "",
  cessRate: "",
  ...over,
});

/** S5 allows 1–100 item lines. */
export const MAX_ITEM_LINES = 100;

/** What the builder's fields hold — raw text, as typed. */
export interface EntryForm {
  type: EntryType;
  date: string;
  narration: string;
  partyLedgerId: string;
  taxableValue: string;
  gstRate: GstRate;
  placeOfSupply: PlaceOfSupply;
  amount: string;
  cashBankLedgerId: string;
  payTo: PayTo;
  expenseLedgerId: string;
  /** sales/purchase only */
  mode: EntryMode;
  /** sales/purchase in "items" mode */
  items: EntryItemRow[];
  /** purchase: the supplier's invoice no. / date (plan 0018 A6) */
  partyInvoiceNo: string;
  partyInvoiceDate: string;
  /** sales: optional invoice no. from another billing system */
  externalInvoiceNo: string;
  /** credit/debit note (plan 0018 B4): the linked original, or "" when typed */
  againstVoucherId: string;
  /** … typed when there is no linked original (both required then) */
  originalInvoiceNo: string;
  originalInvoiceDate: string;
  noteReason: NoteReason | "";
  /**
   * Purchase (plan 0018 E-C3): the user's explicit choice, or null to follow
   * the supplier's `reverse_charge_default` (then nothing is sent).
   */
  reverseCharge: boolean | null;
  /** money-only sales/purchase/notes (E-C3): cess %, "" = none */
  cessRate: string;
}

export function emptyEntryForm(type: EntryType, date: string): EntryForm {
  return {
    type,
    date,
    narration: "",
    partyLedgerId: "",
    taxableValue: "",
    gstRate: "18",
    placeOfSupply: "auto",
    amount: "",
    cashBankLedgerId: "",
    payTo: "party",
    expenseLedgerId: "",
    mode: "amount",
    items: [newEntryItemRow()],
    partyInvoiceNo: "",
    partyInvoiceDate: "",
    externalInvoiceNo: "",
    againstVoucherId: "",
    originalInvoiceNo: "",
    originalInvoiceDate: "",
    noteReason: "",
    reverseCharge: null,
    cessRate: "",
  };
}

/** Longest invoice no. the server stores (A-C1). */
export const MAX_INVOICE_NO = 32;

/**
 * The invoice fields a sales/purchase intent carries — only the ones typed,
 * only for the type that owns them (A-C1). Missing values are fine at draft
 * save; `postRequirement` is what Save & post checks.
 */
function invoiceFields(form: EntryForm) {
  if (form.type === "purchase") {
    const no = form.partyInvoiceNo.trim();
    return {
      ...(form.reverseCharge === null ? {} : { reverse_charge: form.reverseCharge }),
      ...(no ? { party_invoice_no: no } : {}),
      ...(form.partyInvoiceDate
        ? { party_invoice_date: form.partyInvoiceDate }
        : {}),
    };
  }
  const ext = form.externalInvoiceNo.trim();
  return ext ? { external_invoice_no: ext } : {};
}

/** A "Regular" supplier: has a GSTIN and is registered as Regular (A-reading 3). */
export const isRegularSupplier = (p: PartyRow | undefined | null) =>
  !!p && !!p.gstin && p.registration_type === "Regular";

/**
 * Whether the purchase "Reverse charge" box shows ticked: the user's choice,
 * else the supplier's default (E-C3), else forward charge.
 */
export const reverseChargeShown = (
  form: Pick<EntryForm, "reverseCharge">,
  supplier: PartyRow | undefined | null
) => form.reverseCharge ?? !!supplier?.reverse_charge_default;

export const INVOICE_REQUIRED_MESSAGE =
  "Enter the supplier's invoice no. and date before posting";

/**
 * Why Save & post must wait, or null. Only a purchase from a Regular supplier
 * needs the supplier's invoice no. AND date (server 409 otherwise); drafts,
 * sales and unregistered/composition suppliers never do. `supplier` is
 * undefined while the party list is not known: the server still decides.
 */
export function postRequirement(
  form: EntryForm,
  supplier: PartyRow | undefined | null
): string | null {
  if (form.type !== "purchase" || !isRegularSupplier(supplier)) return null;
  return form.partyInvoiceNo.trim() && form.partyInvoiceDate
    ? null
    : INVOICE_REQUIRED_MESSAGE;
}

/** Client-side check of the A-C1 rules the user can fix before saving. */
export function invoiceFieldProblem(form: EntryForm): string | null {
  const no = (form.type === "purchase" ? form.partyInvoiceNo : form.externalInvoiceNo).trim();
  if (no.length > MAX_INVOICE_NO)
    return `Invoice no. can be at most ${MAX_INVOICE_NO} characters`;
  if (
    form.type === "purchase" &&
    form.partyInvoiceDate &&
    form.date &&
    form.partyInvoiceDate > form.date
  )
    return "Invoice date can't be after the entry date";
  return null;
}

/**
 * Plan 0018 B-C3 rules the user can fix before saving (the server still
 * decides): the original is linked or typed (no. + date), a reason is chosen,
 * items only for Return, and the printed dates/numbers are sane.
 */
export function noteFieldProblem(form: EntryForm): string | null {
  if (!isNoteType(form.type)) return null;
  if (!form.partyLedgerId) return null; // the party picker says it
  if (!form.againstVoucherId) {
    const no = form.originalInvoiceNo.trim();
    if (!no || !form.originalInvoiceDate)
      return "Pick the original invoice, or enter its invoice no. and date";
    if (no.length > MAX_INVOICE_NO)
      return `Original invoice no. can be at most ${MAX_INVOICE_NO} characters`;
    if (form.date && form.originalInvoiceDate > form.date)
      return "The note can't be dated before the original invoice";
  }
  if (!form.noteReason) return "Choose a reason for the note";
  if (form.mode === "items" && form.noteReason !== "return")
    return "Items can only be returned when the reason is Return";
  if (form.type === "debit_note") {
    if (form.partyInvoiceNo.trim().length > MAX_INVOICE_NO)
      return `Credit note no. can be at most ${MAX_INVOICE_NO} characters`;
    if (form.partyInvoiceDate && form.date && form.partyInvoiceDate > form.date)
      return "The supplier's credit note date can't be after the entry date";
  }
  return null;
}

/** E-C3: a typed cess % (money-only or any item line) that isn't 0–400. */
export function cessProblem(form: EntryForm): string | null {
  if (form.type !== "sales" && form.type !== "purchase" && !isNoteType(form.type))
    return null;
  const bad =
    form.mode === "items"
      ? form.items.some((r) => !isCessRate(r.cessRate))
      : !isCessRate(form.cessRate);
  return bad ? CESS_PROBLEM : null;
}

/** `cess_rate` for a money-only intent: only when typed. */
const cessField = (form: EntryForm) =>
  form.cessRate.trim() ? { cess_rate: form.cessRate.trim() } : {};

/**
 * Switch Sales/Purchase between "Amount only" and "With items": the other
 * mode's fields are cleared, so nothing typed there is ever sent.
 */
export function switchMode(form: EntryForm, mode: EntryMode): EntryForm {
  if (form.mode === mode) return form;
  return mode === "items"
    ? { ...form, mode, taxableValue: "", gstRate: "18", cessRate: "", items: [newEntryItemRow()] }
    : { ...form, mode, items: [newEntryItemRow()] };
}

const blankItemRow = (r: EntryItemRow) =>
  !r.stockItemId && !r.qty.trim() && !r.rate.trim();

/**
 * S5 `items`, or null while any non-blank row is incomplete (or none is
 * filled). Text passes through as typed; the server computes every figure.
 */
export function toItemsIntent(rows: EntryItemRow[]) {
  const filled = rows.filter((r) => !blankItemRow(r));
  if (filled.length === 0 || filled.length > MAX_ITEM_LINES) return null;
  if (
    filled.some(
      (r) =>
        !r.stockItemId || !isQty(r.qty) || !isRate(r.rate) || !isCessRate(r.cessRate)
    )
  )
    return null;
  return filled.map((r) => ({
    stock_item_id: r.stockItemId,
    qty: r.qty.trim(),
    rate: r.rate.trim(),
    ...(r.gstRate ? { gst_rate: r.gstRate } : {}),
    ...(r.cessRate.trim() ? { cess_rate: r.cessRate.trim() } : {}),
  }));
}

/**
 * A typed rupee amount as the wire's 2-decimal string, or null when it is not a
 * positive amount. Text formatting only ("10000" → "10000.00"); no maths.
 */
export function toMoneyString(raw: string): string | null {
  const m = raw
    .trim()
    .replace(/,/g, "")
    .match(/^(\d+)(?:\.(\d{0,2}))?$/);
  if (!m) return null;
  const whole = m[1].replace(/^0+(?=\d)/, "");
  const frac = (m[2] ?? "").padEnd(2, "0");
  if (/^0+$/.test(whole) && /^0+$/.test(frac)) return null;
  return `${whole}.${frac}`;
}

/**
 * The EntryIntent for C4/C5, or null while a field its type needs is missing —
 * an incomplete intent is never sent. Fields of other types are left out.
 */
export function toEntryIntent(
  form: EntryForm,
  fyId: string | null
): EntryIntent | null {
  if (!fyId || !form.date) return null;
  if (cessProblem(form)) return null;
  if (
    (form.type === "sales" || form.type === "purchase") &&
    invoiceFieldProblem(form)
  )
    return null;
  const base: EntryIntent = { type: form.type, fy_id: fyId, date: form.date };
  const narration = form.narration.trim();
  if (narration) base.narration = narration;

  if (isNoteType(form.type)) {
    if (!form.partyLedgerId || !form.noteReason || noteFieldProblem(form))
      return null;
    const taxable = toMoneyString(form.taxableValue);
    const items = form.mode === "items" ? toItemsIntent(form.items) : null;
    if (form.mode === "items" ? !items : !taxable) return null;
    const linked = form.againstVoucherId
      ? { against_voucher_id: form.againstVoucherId }
      : {
          original_invoice_no: form.originalInvoiceNo.trim(),
          original_invoice_date: form.originalInvoiceDate,
        };
    const supplierNote =
      form.type === "debit_note"
        ? {
            ...(form.partyInvoiceNo.trim()
              ? { party_invoice_no: form.partyInvoiceNo.trim() }
              : {}),
            ...(form.partyInvoiceDate
              ? { party_invoice_date: form.partyInvoiceDate }
              : {}),
          }
        : {};
    return {
      ...base,
      party_ledger_id: form.partyLedgerId,
      note_reason: form.noteReason,
      ...linked,
      // with an original the tax split follows it (B-C2); typed: as for invoices
      ...(form.againstVoucherId ? {} : { place_of_supply: form.placeOfSupply }),
      ...(items
        ? { items }
        : { taxable_value: taxable!, gst_rate: form.gstRate, ...cessField(form) }),
      ...supplierNote,
    };
  }

  if ((form.type === "sales" || form.type === "purchase") && form.mode === "items") {
    const items = toItemsIntent(form.items);
    if (!form.partyLedgerId || !items) return null;
    return {
      ...base,
      party_ledger_id: form.partyLedgerId,
      place_of_supply: form.placeOfSupply,
      items,
      ...invoiceFields(form),
    };
  }

  if (form.type === "sales" || form.type === "purchase") {
    const taxable = toMoneyString(form.taxableValue);
    if (!form.partyLedgerId || !taxable) return null;
    return {
      ...base,
      party_ledger_id: form.partyLedgerId,
      taxable_value: taxable,
      gst_rate: form.gstRate,
      ...cessField(form),
      place_of_supply: form.placeOfSupply,
      ...invoiceFields(form),
    };
  }

  const amount = toMoneyString(form.amount);
  if (!amount || !form.cashBankLedgerId) return null;
  const money = { ...base, amount, cash_bank_ledger_id: form.cashBankLedgerId };
  if (form.type === "receipt")
    return form.partyLedgerId
      ? { ...money, party_ledger_id: form.partyLedgerId }
      : null;

  // payment
  if (form.payTo === "expense")
    return form.expenseLedgerId
      ? { ...money, pay_to: "expense", expense_ledger_id: form.expenseLedgerId }
      : null;
  return form.partyLedgerId
    ? { ...money, pay_to: "party", party_ledger_id: form.partyLedgerId }
    : null;
}

// ——— pickers ————————————————————————————————————————————————————————

export type EntrySlot = "party" | "cashBank" | "expense";

/** The ledger kinds a picker offers (C1 `kind`). */
export function slotKinds(type: EntryType, slot: EntrySlot): LedgerKind[] {
  if (slot === "cashBank") return ["cash", "bank"];
  if (slot === "expense") return ["expense"];
  return type === "sales" || type === "receipt" || type === "credit_note"
    ? ["customer"]
    : ["supplier"];
}

/** The kind "＋ New ledger" creates from a picker (C3 `kind`). */
export function slotCreateKind(
  type: EntryType,
  slot: EntrySlot
): CreateLedgerInput["kind"] {
  if (slot === "cashBank") return "bank";
  if (slot === "expense") return "expense";
  return slotKinds(type, slot)[0] as "customer" | "supplier";
}

export const ledgersForSlot = (
  ledgers: Ledger[],
  type: EntryType,
  slot: EntrySlot
) => {
  const kinds = slotKinds(type, slot);
  // A party slot takes real parties only: the Sundry Debtors / Creditors
  // control ledgers share the kind but have no party, and the server refuses them.
  return ledgers
    .filter((l) => kinds.includes(l.kind))
    .filter((l) => slot !== "party" || l.party_id !== null)
    .sort((a, b) => a.name.localeCompare(b.name));
};

/** Today, clamped into the FY (when its dates are known). */
export function defaultEntryDate(fy: FinancialYear | null, today: string) {
  if (fy?.start_date && today < fy.start_date) return fy.start_date;
  if (fy?.end_date && today > fy.end_date) return fy.end_date;
  return today;
}

// ——— server calls with their refusals explained ——————————————————————

/** A 404/422 `detail` from the entry routes is a domain message naming the field. */
export function entryRefusal(err: unknown): string | null {
  if (!(err instanceof ApiError) || ![404, 409, 422].includes(err.status))
    return null;
  return typeof err.detail === "string" ? err.detail : err.message;
}

export type PreviewOutcome =
  | { kind: "preview"; preview: EntryPreview }
  | { kind: "refused"; message: string };

/** A refusal is a normal answer (shown under the form), not a thrown error. */
export async function previewOrReason(
  intent: EntryIntent
): Promise<PreviewOutcome> {
  try {
    return { kind: "preview", preview: await api.previewEntry(intent) };
  } catch (err) {
    const message = entryRefusal(err);
    if (message === null) throw err;
    return { kind: "refused", message };
  }
}

export type Outcome<T> =
  { kind: "done"; value: T } | { kind: "refused"; message: string };

/** A 404/409/422 with a text `detail` comes back as a reason to show inline. */
export async function withReason<T>(call: Promise<T>): Promise<Outcome<T>> {
  try {
    return { kind: "done", value: await call };
  } catch (err) {
    const message = entryRefusal(err);
    if (message === null) throw err;
    return { kind: "refused", message };
  }
}

export type LedgerOutcome =
  { kind: "created"; ledger: Ledger } | { kind: "refused"; message: string };

export async function createLedgerOrReason(
  input: CreateLedgerInput
): Promise<LedgerOutcome> {
  try {
    return { kind: "created", ledger: await api.createLedger(input) };
  } catch (err) {
    const message = entryRefusal(err);
    if (message === null) throw err;
    return { kind: "refused", message };
  }
}

export type SaveMode = "draft" | "post";

export type SaveOutcome =
  | { kind: "refused"; message: string }
  /** `postError` set when the draft was saved but posting it was refused */
  | { kind: "saved"; voucher: Voucher; posted: boolean; postError?: string };

/**
 * Save the draft, then post it only when the user chose "Save & post" AND
 * holds `vouchers:post` (maker-checker). A refused post still returns the
 * saved draft, so the caller can land on it and show why.
 */
export async function saveEntry(
  intent: EntryIntent,
  mode: SaveMode,
  role: Role | null | undefined
): Promise<SaveOutcome> {
  let draft: Voucher;
  try {
    draft = await api.createEntry(intent);
  } catch (err) {
    const message = entryRefusal(err);
    if (message === null) throw err;
    return { kind: "refused", message };
  }
  if (mode !== "post" || !can(role, "vouchers:post"))
    return { kind: "saved", voucher: draft, posted: false };
  try {
    return {
      kind: "saved",
      voucher: await postWithReason(draft.id),
      posted: true,
    };
  } catch (err) {
    if (!(err instanceof ApiError)) throw err;
    return {
      kind: "saved",
      voucher: draft,
      posted: false,
      postError: err.message,
    };
  }
}
