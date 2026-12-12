/**
 * The Edit-OCR form (plan 0008, FE3). Pure functions, so they can be tested
 * without a renderer.
 *
 * Every field is held as the text the user typed. The reading's amounts reach
 * the client as JSON numbers; they are only turned into text here and parsed
 * back with `Number()` when sent. The one product the form needs (qty × rate)
 * is worked out exactly in integer paise, and tax always comes from the server
 * (`POST /recompute` now, and again on save).
 */
import type {
  DocumentDetail,
  Invoice,
  LineItem,
  ReviewedInvoice,
} from "@/lib/api/types";
import { ApiError } from "@/lib/api/errors";
import { paiseToDecimal, sumPaise } from "@/lib/money";
import { STATE_CODES } from "@/lib/states";

export type Direction = Invoice["direction"];

export interface EditLine {
  description: string;
  hsn_sac: string;
  quantity: string;
  rate: string;
  /** GST % of the line; tax follows from it (server-side) */
  gst_rate: string;
  taxable_value: string;
  /** its index in the stored items, so it keeps their other fields; null if added */
  src: number | null;
}

export interface EditForm {
  direction: Direction;
  invoice_number: string;
  party_name: string;
  party_gstin: string;
  party_state_code: string;
  party_pincode: string;
  place_of_supply_code: string;
  /** YYYY-MM-DD, or "" when the stored date isn't one */
  invoice_date: string;
  /** always at least one, so the item fields always show */
  lines: EditLine[];
  /** the invoice's taxable total; with one line it is that line's taxable */
  taxable: string;
  /** shown only: the server works tax out again on save */
  cgst: string;
  sgst: string;
  igst: string;
  total: string;
  /**
   * The total as printed, or as the reviewer typed it. A preview overwrites
   * `total`, so the round-off is always derived from this one (D-012).
   */
  printed_total: string;
}

export type FieldErrors = Partial<Record<string, string>>;

/**
 * Statuses the server lets a reviewer save over (and that are still open).
 * A `rejected_duplicate` save is "Fix & re-check" (BE4.3): a clean identity
 * moves it to Review, a real duplicate stays rejected.
 */
const EDITABLE = new Set([
  "extracted",
  "reviewed",
  "partially_bridged",
  "rejected_duplicate",
]);

/** Saving this document re-checks it for duplicates (Fix & re-check). */
export const isFixAndRecheck = (detail: Pick<DocumentDetail, "status">) =>
  detail.status === "rejected_duplicate";

/** Whether this document's reading can be corrected from the inbox. */
export function canEditReading(detail: DocumentDetail): boolean {
  return (
    detail.kind === "invoice" &&
    detail.discarded_at === null &&
    EDITABLE.has(detail.status) &&
    (detail.extraction?.invoices?.length ?? 0) > 0
  );
}

const text = (n: number | null | undefined) =>
  n === null || n === undefined || !Number.isFinite(n) ? "" : String(n);

const ISO_DATE = /^\d{4}-\d{2}-\d{2}$/;
const BLANK_LINE: EditLine = {
  description: "",
  hsn_sac: "",
  quantity: "",
  rate: "",
  gst_rate: "",
  taxable_value: "",
  src: null,
};

/** The form for one stored invoice (the full reading, not the inbox summary). */
export function formFromInvoice(inv: Invoice): EditForm {
  const lines = inv.items.map((it, src) => ({
    src,
    description: it.description ?? "",
    hsn_sac: it.hsn_sac ?? "",
    quantity: text(it.quantity),
    rate: text(it.rate),
    gst_rate: text(it.gst_rate),
    taxable_value: text(it.taxable_value),
  }));
  return {
    direction: inv.direction,
    invoice_number: inv.invoice_number ?? "",
    party_name: inv.party_name ?? "",
    party_gstin: inv.party_gstin ?? "",
    party_state_code: inv.party_state_code ?? "",
    party_pincode: inv.party_pincode ?? "",
    place_of_supply_code: inv.place_of_supply_code ?? "",
    invoice_date: ISO_DATE.test(inv.invoice_date ?? "") ? inv.invoice_date : "",
    lines: lines.length > 0 ? lines : [{ ...BLANK_LINE }],
    taxable: text(inv.taxable_total),
    cgst: text(inv.tax?.cgst),
    sgst: text(inv.tax?.sgst),
    igst: text(inv.tax?.igst),
    total: text(inv.invoice_total),
    printed_total: text(inv.invoice_total),
  };
}

// ——— exact decimals ————————————————————————————————————————————————————

const QUANTITY = /^\d+(\.\d+)?$/;
const AMOUNT = /^\d+(\.\d{1,2})?$/;

function scaled(value: string): { digits: bigint; scale: number } | null {
  if (!QUANTITY.test(value)) return null;
  const [int, frac = ""] = value.split(".");
  return { digits: BigInt(int + frac), scale: frac.length };
}

/** a × b, exact, rounded half-up to 2 dp ("12.5" × "3.333" → "41.66"). */
export function multiplyDecimal(a: string, b: string): string | null {
  const x = scaled(a.trim());
  const y = scaled(b.trim());
  if (!x || !y) return null;
  let digits = x.digits * y.digits;
  let scale = x.scale + y.scale;
  if (scale < 2) {
    digits *= BigInt(10) ** BigInt(2 - scale);
    scale = 2;
  }
  const divisor = BigInt(10) ** BigInt(scale - 2);
  const paise = (digits * BigInt(2) + divisor) / (divisor * BigInt(2));
  return paiseToDecimal(paise);
}

/** Sum of decimal strings, exact; null if any is unreadable. */
function sumDecimal(values: string[]): string | null {
  const paise = sumPaise(values.map((v) => v.trim() || "0"));
  return paise === null ? null : paiseToDecimal(paise);
}

// ——— lines ——————————————————————————————————————————————————————————————

/** Appends a blank line. */
export function addLine(form: EditForm): EditForm {
  // a single line's taxable value lives in the Taxable box: carry it over
  const lines =
    form.lines.length === 1
      ? [{ ...form.lines[0], taxable_value: Number(form.taxable) ? form.taxable : "" }]
      : form.lines;
  return { ...form, lines: [...lines, { ...BLANK_LINE }] };
}

/** Drops line `n`; the last one can't be removed. */
export function removeLine(form: EditForm, n: number): EditForm {
  if (form.lines.length <= 1) return form;
  const lines = form.lines.filter((_, i) => i !== n);
  const filled = lines.some((l) => l.taxable_value.trim());
  const taxable = filled
    ? (sumDecimal(lines.map((l) => l.taxable_value)) ?? form.taxable)
    : "";
  return { ...form, lines, taxable };
}

// ——— recompute ———————————————————————————————————————————————————————————

/** Each line with a quantity and a rate gets taxable = qty × rate. */
export function applyQtyRate(form: EditForm): EditForm {
  const lines = effectiveLines(form).map((line) => {
    const product = multiplyDecimal(line.quantity, line.rate);
    return product === null ? line : { ...line, taxable_value: product };
  });
  const filled = lines.some((l) => l.taxable_value.trim());
  const taxable = filled
    ? (sumDecimal(lines.map((l) => l.taxable_value)) ?? form.taxable)
    : form.taxable;
  return { ...form, lines, taxable };
}

/**
 * The stored invoice with the form laid over it, as `POST /recompute` takes it.
 * The server ignores the stored tax and journal and works them out again.
 */
export function invoiceForRecompute(
  stored: Invoice,
  initial: EditForm,
  form: EditForm
): Invoice {
  const edit = reviewedInvoice(stored, initial, form);
  return {
    ...stored,
    ...edit,
    items: edit.items ?? stored.items,
    invoice_total: num(form.printed_total) ?? stored.invoice_total,
  } as Invoice;
}

/**
 * Take the server's tax; the total becomes taxable + tax + round-off, summed
 * exactly (D-012: dropping the printed round-off saves a wrong total).
 */
export function withServerTax(form: EditForm, result: Invoice): EditForm {
  const taxable = text(result.taxable_total) || form.taxable;
  const cgst = text(result.tax?.cgst);
  const sgst = text(result.tax?.sgst);
  const igst = text(result.tax?.igst);
  const cess = text(result.tax?.cess);
  const roundOff = text(result.tax?.round_off);
  const lines =
    result.items.length === form.lines.length
      ? form.lines.map((line, i) => ({
          ...line,
          taxable_value: text(result.items[i].taxable_value),
        }))
      : form.lines;
  const total =
    sumDecimal([taxable, cgst, sgst, igst, cess, roundOff]) ?? form.total;
  return { ...form, lines, taxable, cgst, sgst, igst, total };
}

/**
 * Whether the form's numbers can be sent to `/recompute` for a live preview
 * of tax and total (anything unreadable is left for Save's validation).
 */
export function canPreviewTax(form: EditForm): boolean {
  const ok = (v: string, re: RegExp) => !v.trim() || re.test(v.trim());
  return (
    ok(form.taxable, AMOUNT) &&
    form.lines.every(
      (l) =>
        ok(l.quantity, QUANTITY) &&
        ok(l.rate, QUANTITY) &&
        ok(l.gst_rate, QUANTITY) &&
        ok(l.taxable_value, AMOUNT)
    )
  );
}

/** Whether any invoice in the editor differs from what was loaded. */
export const isDirty = (forms: EditForm[], initial: EditForm[]) =>
  forms.some((f, i) => JSON.stringify(f) !== JSON.stringify(initial[i]));

// ——— save ————————————————————————————————————————————————————————————————

/** Errors keyed by input id (`total`, `quantity-0`, …); empty when valid. */
export function validateForm(form: EditForm, initial: EditForm): FieldErrors {
  const errors: FieldErrors = {};
  form.lines.forEach((line, i) => {
    if (line.quantity.trim() && !QUANTITY.test(line.quantity.trim()))
      errors[`quantity-${i}`] = "Enter a number, like 10 or 2.5";
    if (line.rate.trim() && !QUANTITY.test(line.rate.trim()))
      errors[`rate-${i}`] = "Enter a number, like 100 or 99.5";
    if (
      line.gst_rate.trim() &&
      !(QUANTITY.test(line.gst_rate.trim()) && Number(line.gst_rate) <= 100)
    )
      errors[`gst-${i}`] = "Enter a GST rate, like 18 or 5";
    if (line.taxable_value.trim() && !AMOUNT.test(line.taxable_value.trim()))
      errors[`taxable-${i}`] = "Enter an amount with up to 2 decimals";
  });
  if (form.taxable.trim() && !AMOUNT.test(form.taxable.trim()))
    errors.taxable = "Enter an amount with up to 2 decimals";
  if (!AMOUNT.test(form.total.trim()))
    errors.total = "Enter the invoice total, with up to 2 decimals";
  // a misread stored GSTIN doesn't block saving other fixes
  if (
    form.party_gstin !== initial.party_gstin &&
    form.party_gstin &&
    !/^[0-9A-Z]{15}$/.test(form.party_gstin)
  )
    errors.party_gstin = "A GSTIN has 15 letters and digits";
  if (
    form.party_pincode !== initial.party_pincode &&
    form.party_pincode &&
    !/^\d{6}$/.test(form.party_pincode)
  )
    errors.party_pincode = "A pincode has 6 digits";
  return errors;
}

const num = (value: string) => (value.trim() ? Number(value.trim()) : null);
const sameLine = (a: EditLine, b: EditLine) =>
  (Object.keys(a) as (keyof EditLine)[]).every((k) => a[k] === b[k]);
const isBlank = (line: EditLine) =>
  Object.values(line).every((v) => typeof v !== "string" || !v.trim());
/** An added line nobody filled in is not an item. */
const sendable = (form: EditForm) =>
  effectiveLines(form).filter((l) => l.src !== null || !isBlank(l));

/** With one line, the invoice's Taxable box is that line's taxable value. */
export function effectiveLines(form: EditForm): EditLine[] {
  return form.lines.length === 1
    ? [{ ...form.lines[0], taxable_value: form.taxable }]
    : form.lines;
}

/**
 * The reviewed reading for `PUT …/extraction`: only what changed, since an
 * omitted field is left as stored. Lines go as a whole (the server replaces
 * them), each keeping its own stored line's unit and the rest. Tax is never
 * sent: the server works it out.
 */
export function reviewedInvoice(
  stored: Invoice,
  initial: EditForm,
  form: EditForm
): ReviewedInvoice {
  const edit: ReviewedInvoice = {};
  if (form.direction !== initial.direction) edit.direction = form.direction;
  for (const key of [
    "invoice_number",
    "party_name",
    "party_gstin",
    "party_pincode",
    "place_of_supply_code",
    "invoice_date",
  ] as const) {
    if (form[key] !== initial[key]) edit[key] = form[key].trim();
  }

  // the server fills a place-of-supply name from its code, but not the party's
  // state name, which the GSTR completeness check reads
  if (form.party_state_code !== initial.party_state_code) {
    edit.party_state_code = form.party_state_code;
    edit.party_state = STATE_CODES[form.party_state_code] ?? "";
  }

  const before = sendable(initial);
  const after = sendable(form);
  // `src` is compared too, so a removal in the middle counts
  const linesChanged =
    after.length !== before.length ||
    after.some((line, i) => !sameLine(line, before[i]));
  const noStoredItems = stored.items.length === 0;
  if (linesChanged && !(noStoredItems && after.every(isBlank))) {
    edit.items = after.map((line) => {
      const kept: Partial<LineItem> =
        line.src === null ? {} : { ...stored.items[line.src] };
      delete kept.ledger; // the nominal ledger is derived, so never sent
      return {
        unit: "",
        disc_pct: null,
        amount: null,
        ...kept,
        description: line.description.trim(),
        hsn_sac: line.hsn_sac.trim(),
        quantity: num(line.quantity),
        rate: num(line.rate),
        gst_rate: num(line.gst_rate),
        taxable_value: num(line.taxable_value),
      } as LineItem;
    });
  } else if (noStoredItems && form.taxable !== initial.taxable) {
    // with no lines the taxable total stands on its own
    const taxable = num(form.taxable);
    if (taxable !== null) edit.taxable_total = taxable;
  }

  // by value: the recomputed "2690.00" is the stored "2690", left as stored
  if (num(form.total) !== num(initial.total)) {
    const total = num(form.total);
    if (total !== null) edit.invoice_total = total;
  }
  return edit;
}

// ——— save outcomes ————————————————————————————————————————————————————————

/** What a failed `PUT …/extraction` means for the editor. */
export type SaveFailure =
  /** BE4.2/4.3: the edited GSTIN + invoice no. are already in another document */
  | { kind: "duplicate"; original: { id: string; filename: string } }
  /** BE4.6: Fix & re-check needs both the GSTIN and the invoice no. */
  | { kind: "identity_required"; message: string }
  | { kind: "other"; message: string };

const IDENTITY_REQUIRED =
  "Enter the supplier GSTIN and invoice number to re-check this document.";

const coded = (detail: unknown, code: string) =>
  typeof detail === "object" &&
  detail !== null &&
  (detail as { code?: unknown }).code === code
    ? (detail as Record<string, unknown>)
    : null;

/**
 * The coded 409/422 bodies carry `detail` as an object; every other error
 * (incl. the plain "cannot be reviewed" 409) has a string `detail`, already
 * turned into a safe message by the API client.
 */
export function saveFailure(err: unknown): SaveFailure {
  if (!(err instanceof ApiError))
    return { kind: "other", message: "Something went wrong. Please try again." };
  const dup = err.status === 409 ? coded(err.detail, "duplicate") : null;
  const original = dup?.original as { id?: unknown; filename?: unknown } | undefined;
  if (original && typeof original.id === "string")
    return {
      kind: "duplicate",
      original: {
        id: original.id,
        filename:
          typeof original.filename === "string" ? original.filename : "another document",
      },
    };
  const idReq = err.status === 422 ? coded(err.detail, "identity_required") : null;
  if (idReq)
    return {
      kind: "identity_required",
      message: typeof idReq.message === "string" ? idReq.message : IDENTITY_REQUIRED,
    };
  return { kind: "other", message: err.message };
}
