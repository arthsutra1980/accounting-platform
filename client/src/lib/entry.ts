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
  LedgerKind,
  PayTo,
  PlaceOfSupply,
  Voucher,
} from "@/lib/api/types";
import type { Role } from "@/lib/api/auth-types";
import { can } from "@/lib/auth/permissions";
import { postWithReason } from "@/lib/bridge";
import { isQty, isRate } from "@/lib/stock";

export const ENTRY_TYPES: { type: EntryType; label: string }[] = [
  { type: "sales", label: "Sales" },
  { type: "purchase", label: "Purchase" },
  { type: "receipt", label: "Receipt" },
  { type: "payment", label: "Payment" },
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
  };
}

/**
 * Switch Sales/Purchase between "Amount only" and "With items": the other
 * mode's fields are cleared, so nothing typed there is ever sent.
 */
export function switchMode(form: EntryForm, mode: EntryMode): EntryForm {
  if (form.mode === mode) return form;
  return mode === "items"
    ? { ...form, mode, taxableValue: "", gstRate: "18", items: [newEntryItemRow()] }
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
  if (filled.some((r) => !r.stockItemId || !isQty(r.qty) || !isRate(r.rate)))
    return null;
  return filled.map((r) => ({
    stock_item_id: r.stockItemId,
    qty: r.qty.trim(),
    rate: r.rate.trim(),
    ...(r.gstRate ? { gst_rate: r.gstRate } : {}),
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
  const base: EntryIntent = { type: form.type, fy_id: fyId, date: form.date };
  const narration = form.narration.trim();
  if (narration) base.narration = narration;

  if ((form.type === "sales" || form.type === "purchase") && form.mode === "items") {
    const items = toItemsIntent(form.items);
    if (!form.partyLedgerId || !items) return null;
    return {
      ...base,
      party_ledger_id: form.partyLedgerId,
      place_of_supply: form.placeOfSupply,
      items,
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
      place_of_supply: form.placeOfSupply,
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
  return type === "sales" || type === "receipt" ? ["customer"] : ["supplier"];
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
