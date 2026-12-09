/**
 * Credit / debit note helpers (plan 0018 Phase B, B4). Pure: choosing the
 * candidate originals and pre-filling the form from the one picked. No tax or
 * limit maths — the remaining amounts are the server's `note_balance`; the
 * client only copies them into the fields and shows them.
 */
import {
  GST_RATES,
  type GstRate,
  type EntryType,
  type Ledger,
  type NoteBalance,
  type NoteReason,
  type Voucher,
} from "@/lib/api/types";
import {
  newEntryItemRow,
  type EntryForm,
  type EntryItemRow,
} from "@/lib/entry";

/** The voucher type code of the original a note of this type is against. */
export const originalTypeCode = (type: EntryType) =>
  type === "credit_note" ? "SALES" : "PURCHASE";

export const NOTE_PARTY_LABEL: Partial<Record<EntryType, string>> = {
  credit_note: "Customer",
  debit_note: "Supplier",
};

export const REASON_LABEL: Record<NoteReason, string> = {
  return: "Return",
  price_change: "Price change",
  other: "Other",
};

/** A note type name as the server lists it (code, nature or name) → label. */
export function noteTypeLabel(type: string): string {
  const t = type.toLowerCase().replace(/[\s_-]+/g, "");
  if (t === "creditnote") return "Credit note";
  if (t === "debitnote") return "Debit note";
  return type;
}

/** The party's ledger on a voucher: the first line on a party's ledger. */
export function partyLedgerOf(
  voucher: Pick<Voucher, "lines">,
  ledgers: Ledger[]
): string {
  const byId = new Map(ledgers.map((l) => [l.id, l]));
  return (
    voucher.lines.find((l) => byId.get(l.ledger_id)?.party_id)?.ledger_id ?? ""
  );
}

/**
 * The party's posted invoices a note of `type` can be raised against: posted
 * vouchers of the right type on the party's ledger (the server re-checks).
 */
export function originalCandidates(
  vouchers: Voucher[],
  typeCodeById: Map<string, string>,
  type: EntryType,
  partyLedgerId: string
): Voucher[] {
  if (!partyLedgerId) return [];
  const code = originalTypeCode(type);
  return vouchers
    .filter(
      (v) =>
        v.status === "posted" &&
        typeCodeById.get(v.voucher_type_id) === code &&
        v.lines.some((l) => l.ledger_id === partyLedgerId)
    )
    .sort(
      (a, b) =>
        b.date.localeCompare(a.date) ||
        (b.number ?? "").localeCompare(a.number ?? "")
    );
}

const positive = (v: string) => Number(v) > 0;
const knownRate = (r: string) => (GST_RATES as readonly string[]).includes(r);

/**
 * Item rows copied from the original: what is still returnable
 * (`note_balance.items`) at the original's rate and GST; the whole original
 * when the balance is unknown. The user trims the quantities.
 */
export function itemRowsFromOriginal(original: Voucher): EntryItemRow[] {
  const items = original.items ?? [];
  const left = original.note_balance?.items;
  const rows = items
    .filter((it) => !it.is_contra)
    .map((it) => {
      const remaining = left
        ? left.find((b) => b.stock_item_id === it.stock_item_id)?.qty
        : it.qty;
      return { it, qty: remaining ?? "0" };
    })
    .filter(({ qty }) => positive(qty))
    .map(({ it, qty }) =>
      newEntryItemRow({
        stockItemId: it.stock_item_id,
        qty,
        rate: it.rate,
        gstRate: it.gst_rate && knownRate(it.gst_rate) ? it.gst_rate : "",
      })
    );
  return rows.length ? rows : [newEntryItemRow()];
}

/** The first rate with something left, as the amount-mode default. */
function firstRate(original: Voucher): { taxable: string; rate: string } | null {
  const left = original.note_balance?.by_rate.find((r) => positive(r.taxable));
  if (left) return { taxable: left.taxable, rate: left.gst_rate };
  if (original.note_balance) return null; // nothing left to credit
  const line = original.gst_lines?.[0];
  return line ? { taxable: line.taxable_value, rate: line.gst_rate } : null;
}

/** The amount-mode fields from the original's first rate with something left. */
export function amountFromOriginal(
  original: Voucher,
  current: GstRate
): { taxableValue: string; gstRate: GstRate } {
  const first = firstRate(original);
  return {
    taxableValue: first?.taxable ?? "",
    gstRate: first && knownRate(first.rate) ? (first.rate as GstRate) : current,
  };
}

/**
 * Link the form to `original` and pre-fill what the note starts from: the
 * party, and either its remaining items (reason Return, stock on) or the first
 * rate with its remaining taxable value. The typed-original fields are cleared
 * (they are ignored once linked, B-C3).
 */
export function applyOriginal(
  form: EntryForm,
  original: Voucher,
  ledgers: Ledger[],
  allowItems: boolean
): EntryForm {
  const next: EntryForm = {
    ...form,
    againstVoucherId: original.id,
    originalInvoiceNo: "",
    originalInvoiceDate: "",
    partyLedgerId: form.partyLedgerId || partyLedgerOf(original, ledgers),
  };
  if (
    allowItems &&
    form.noteReason === "return" &&
    (original.items ?? []).some((it) => !it.is_contra)
  )
    return {
      ...next,
      mode: "items",
      taxableValue: "",
      items: itemRowsFromOriginal(original),
    };
  return {
    ...next,
    mode: "amount",
    items: [newEntryItemRow()],
    ...amountFromOriginal(original, next.gstRate),
  };
}

export const hasBalance = (b: NoteBalance | null | undefined) =>
  !!b && (b.by_rate.some((r) => positive(r.taxable)) || b.items.some((i) => positive(i.qty)));
