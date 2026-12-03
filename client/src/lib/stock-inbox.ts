/**
 * Pure helpers for the inbox stock chip, the mappings list and the T1–T7
 * payloads (plan 0012b, ADR-0031). P4: the status, the permission flags and
 * every message come from the server; this file only reads them defensively,
 * words them, builds request bodies and gates. All OCR text stays plain text.
 */
import type {
  DocumentInvoice,
  LineStock,
  LineStockStatus,
  LineStockVia,
  StockItemFromLineInput,
  StockMapping,
  StockMappingInput,
} from "@/lib/api/types";
import { ApiError } from "@/lib/api/errors";
import { GST_RATES } from "@/lib/api/types";
import { UQC_UNITS } from "@/lib/stock";

type Line = DocumentInvoice["items"][number];

const STATUSES: LineStockStatus[] = [
  "matched",
  "needs_item",
  "needs_unit",
  "needs_qty",
  "not_stock",
];
const VIAS: LineStockVia[] = [
  "mapping_party",
  "mapping",
  "name",
  "sac",
  "disabled",
];

const str = (v: unknown): string | null =>
  typeof v === "string" ? v : null;

/**
 * T1 `stock` read defensively: absent, malformed or an unknown status → null
 * (nothing is shown rather than a guess); an unknown `via` → null.
 */
export function parseLineStock(raw: unknown): LineStock | null {
  if (!raw || typeof raw !== "object") return null;
  const r = raw as Record<string, unknown>;
  if (!STATUSES.includes(r.status as LineStockStatus)) return null;
  return {
    status: r.status as LineStockStatus,
    via: VIAS.includes(r.via as LineStockVia) ? (r.via as LineStockVia) : null,
    description_key: str(r.description_key) ?? "",
    stock_item_id: str(r.stock_item_id),
    stock_item_name: str(r.stock_item_name),
    stock_item_unit: str(r.stock_item_unit),
    mapping_id: str(r.mapping_id),
    mapping_party_id: str(r.mapping_party_id),
    can_add_mapping: r.can_add_mapping === true,
    can_change_mapping: r.can_change_mapping === true,
    message: str(r.message),
  };
}

/** The stock block of a line, or null when there is nothing to show. */
export function lineStock(line: Line): LineStock | null {
  const s = parseLineStock(line.stock);
  return s && s.via !== "disabled" ? s : null;
}

// ——— chip wording ————————————————————————————————————————————————————

export type ChipTone = "good" | "warn" | "bad" | "neutral";

const VIA_TEXT: Record<LineStockVia, string> = {
  mapping_party: "party mapping",
  mapping: "mapping",
  name: "name",
  sac: "SAC",
  disabled: "",
};

export interface ChipView {
  label: string;
  tone: ChipTone;
  /** "via party mapping" etc.; null when the server gave no `via` */
  via: string | null;
}

export function chipView(s: LineStock): ChipView {
  const via = s.via ? VIA_TEXT[s.via] || null : null;
  switch (s.status) {
    case "matched":
      return { label: "Matched", tone: "good", via };
    case "not_stock":
      return { label: "Not stock", tone: "neutral", via };
    case "needs_item":
      return { label: "Needs item", tone: "warn", via: null };
    case "needs_unit":
      return { label: "Needs unit", tone: "bad", via };
    case "needs_qty":
      return { label: "Needs qty", tone: "bad", via };
  }
}

/** Statuses that stop the invoice from being drafted. */
export const needsAttention = (s: LineStock | null) =>
  !!s &&
  (s.status === "needs_item" ||
    s.status === "needs_unit" ||
    s.status === "needs_qty");

/** Header text: "2 lines need attention" (derived from server statuses). */
export function attentionText(invoice: DocumentInvoice): string | null {
  const n = invoice.items.filter((l) => needsAttention(lineStock(l))).length;
  if (n === 0) return null;
  return `${n} ${n === 1 ? "line needs" : "lines need"} attention`;
}

export const LIVE_DRAFT_NOTE =
  "Mapping changes apply to new drafts — delete the draft and bridge again";

/** What the actions row offers for a line (flags from the server). */
export function lineActions(s: LineStock) {
  return {
    choose: s.can_add_mapping || s.can_change_mapping,
    create: s.status === "needs_item" && s.can_add_mapping,
    notStock: s.can_add_mapping || s.can_change_mapping,
    forget: s.can_change_mapping && !!s.mapping_id,
    changing: s.status !== "needs_item",
  };
}

// ——— request bodies ———————————————————————————————————————————————————

/** T3 body. Scoped only when asked and the invoice has a known party. */
export function mappingInput(args: {
  description: string;
  stockItemId: string | null;
  scoped: boolean;
  partyId: string | null | undefined;
  documentId: string | null;
}): StockMappingInput {
  return {
    description: args.description,
    stock_item_id: args.stockItemId,
    party_id: args.scoped ? (args.partyId ?? null) : null,
    document_id: args.documentId,
  };
}

// ——— create item from a line (T6) ———————————————————————————————————————

/** The plan's reading-unit → UQC map (a prefill only; the server decides). */
const UNIT_ALIASES: Record<string, string> = {
  nos: "NOS", no: "NOS", number: "NOS",
  pc: "PCS", pcs: "PCS", piece: "PCS", pieces: "PCS",
  kg: "KGS", kgs: "KGS",
  g: "GMS", gm: "GMS", gms: "GMS",
  l: "LTR", ltr: "LTR", litre: "LTR",
  ml: "MLT",
  m: "MTR", mtr: "MTR", metre: "MTR",
  box: "BOX", set: "SET",
  dozen: "DOZ", doz: "DOZ",
  pair: "PRS", prs: "PRS",
};

export function guessUnit(unit: string | null | undefined): string {
  const u = (unit ?? "").trim().toLowerCase().replace(/\.$/, "");
  const mapped = UNIT_ALIASES[u];
  if (mapped) return mapped;
  const upper = u.toUpperCase();
  return (UQC_UNITS as readonly string[]).includes(upper) ? upper : "NOS";
}

/** "18" → "18"; 0.25 → "0.25"; a rate outside the allowed set → "". */
export function guessGstRate(rate: number | null | undefined): string {
  if (rate === null || rate === undefined) return "";
  const s = String(rate);
  return (GST_RATES as readonly string[]).includes(s) ? s : "";
}

export interface LineItemForm {
  name: string;
  unit: string;
  hsn_sac: string;
  gst_rate: string;
}

export const lineItemForm = (line: Line): LineItemForm => ({
  name: (line.description ?? "").trim().replace(/\s+/g, " ").slice(0, 120),
  unit: guessUnit(line.unit),
  hsn_sac: /^(\d{4}|\d{6}|\d{8})$/.test(line.hsn_sac ?? "")
    ? (line.hsn_sac as string)
    : "",
  gst_rate: guessGstRate(line.gst_rate),
});

export function lineItemProblem(f: LineItemForm): string | null {
  if (!f.name.trim()) return "Give the item a name.";
  if (f.name.trim().length > 120) return "Give the item a shorter name";
  if (!f.gst_rate) return "Choose a GST rate for this item";
  if (f.hsn_sac.trim() && !/^(\d{4}|\d{6}|\d{8})$/.test(f.hsn_sac.trim()))
    return "HSN/SAC is 4, 6 or 8 digits.";
  return null;
}

/** T6 body: blanks left out so the server's defaults apply. */
export function itemFromLineInput(
  stock: LineStock,
  form: LineItemForm,
  scoped: boolean
): StockItemFromLineInput {
  const input: StockItemFromLineInput = {
    description_key: stock.description_key,
    party_scoped: scoped,
    name: form.name.trim(),
    unit: form.unit,
    gst_rate: form.gst_rate,
  };
  if (form.hsn_sac.trim()) input.hsn_sac = form.hsn_sac.trim();
  return input;
}

// ——— refusals ———————————————————————————————————————————————————————

/**
 * T3/T4/T6 refusals (403/404/409/422): the server's own text, because here a
 * 403 means "only an accountant can change an existing mapping" — not a stale
 * role. A pydantic 422 (list detail) gets a generic line.
 */
export function mappingRefusal(err: unknown): string | null {
  if (!(err instanceof ApiError) || ![403, 404, 409, 422].includes(err.status))
    return null;
  if (typeof err.detail === "string" && err.detail) return err.detail;
  return err.status === 422
    ? "That couldn't be saved. Check the fields and try again."
    : err.message;
}

// ——— mappings list (T5) ———————————————————————————————————————————————

export const mappingScope = (m: StockMapping) =>
  m.party_id ? (m.party_name ?? "One party") : "All parties";

export const mappingTarget = (m: StockMapping) =>
  m.stock_item_id ? (m.stock_item_name ?? "Item") : "Not stock";

/** "2 Dec 2026" (UTC, so the same everywhere); unreadable → "". */
export function formatChangedOn(iso: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  return d.toLocaleDateString("en-GB", {
    day: "numeric",
    month: "short",
    year: "numeric",
    timeZone: "UTC",
  });
}

/** "Ravi · 2 Dec 2026". */
export function changedBy(m: StockMapping): string {
  return [m.updated_by_name, formatChangedOn(m.updated_at)]
    .filter(Boolean)
    .join(" · ");
}
