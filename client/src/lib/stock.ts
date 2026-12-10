/**
 * Pure helpers for the Stock screens (plan 0012, ADR-0030). P4: every
 * quantity, value, average and status comes from the server (S1–S8); this
 * file only formats strings, builds request bodies and links, and gates.
 */
import type {
  CompanyView,
  OpeningStock,
  OpeningStockInput,
  StockItemInput,
  StockItemPatch,
  StockItemRow,
  StockStatus,
} from "@/lib/api/types";
import type { Role } from "@/lib/api/auth-types";
import { can } from "@/lib/auth/permissions";
import { money } from "@/lib/money";

/** The fixed UQC list (contract); S1 `units` is preferred when loaded. */
export const UQC_UNITS = [
  "NOS",
  "PCS",
  "BOX",
  "SET",
  "PAC",
  "KGS",
  "GMS",
  "TON",
  "LTR",
  "MLT",
  "MTR",
  "CMS",
  "SQM",
  "SQF",
  "BAG",
  "BTL",
  "CAN",
  "DOZ",
  "PRS",
  "ROL",
  "OTH",
] as const;

export const NAME_MAX = 120;

// ——— formatting (strings only — never floats) ————————————————————————

const DECIMAL = /^(-?)(\d+)(?:\.(\d+))?$/;

function groupIndian(digits: string): string {
  if (digits.length <= 3) return digits;
  const head = digits.slice(0, -3).replace(/\B(?=(\d{2})+(?!\d))/g, ",");
  return `${head},${digits.slice(-3)}`;
}

/** A server decimal with en-IN grouping; `trim` drops trailing zeros. */
function grouped(value: string, trim: boolean): string | null {
  const m = DECIMAL.exec(value.trim());
  if (!m) return null;
  const [, sign, rawInt, rawFrac = ""] = m;
  const int = rawInt.replace(/^0+(?=\d)/, "");
  const frac = trim ? rawFrac.replace(/0+$/, "") : rawFrac;
  const isZero = !/[1-9]/.test(int + frac);
  return `${sign && !isZero ? "-" : ""}${groupIndian(int)}${frac ? `.${frac}` : ""}`;
}

/** "12.000" → "12", "1500.500" → "1,500.5", "-2.000" → "-2". */
export function formatQty(value: string | null | undefined): string {
  if (value === null || value === undefined) return "—";
  return grouped(value, true) ?? "—";
}

/** A 4-dp rate/average as "₹9,333.3333" (as the server sent it); null → "—". */
export function formatRate(value: string | null | undefined): string {
  if (value === null || value === undefined) return "—";
  const g = grouped(value, false);
  if (g === null) return "—";
  return g.startsWith("-") ? `-₹${g.slice(1)}` : `₹${g}`;
}

/** A 2-dp value as "₹1,12,000.00". */
export const formatValue = (value: string | null | undefined) =>
  value === null || value === undefined ? "—" : money(value).formatted;

/** "18" → "18%", "0.25" → "0.25%". */
export const formatGstRate = (rate: string | null | undefined) =>
  rate === null || rate === undefined || rate === "" ? "—" : `${rate}%`;

export const STATUS_LABEL: Record<StockStatus, string> = {
  ok: "OK",
  low: "Reorder",
  negative: "Below zero",
};

/** Pill text: "Reorder < 5" for low items, "Below zero" for negative ones. */
export function statusLabel(item: StockItemRow): string {
  if (item.status === "low" && item.reorder_level)
    return `Reorder < ${formatQty(item.reorder_level)}`;
  return STATUS_LABEL[item.status as StockStatus] ?? item.status;
}

/** S1 banner, when `negative_count > 0`. */
export const negativeBanner = (count: number) =>
  `${count} ${count === 1 ? "item is" : "items are"} below zero — ${
    count === 1 ? "its" : "their"
  } closing value counts as ₹0.`;

/** Client search over the rows on screen (name, HSN/SAC). */
export function filterStock(items: StockItemRow[], query: string) {
  const q = query.trim().toLowerCase();
  if (!q) return items;
  return items.filter(
    (i) =>
      i.name.toLowerCase().includes(q) || (i.hsn_sac ?? "").includes(q)
  );
}

// ——— links ——————————————————————————————————————————————————————————

export const STOCK_HREF = "/masters/stock";

export function movementsHref(
  itemId: string,
  opts: { fy?: string | null; from?: string | null; to?: string | null } = {}
): string {
  const p = new URLSearchParams();
  if (opts.fy) p.set("fy", opts.fy);
  if (opts.from) p.set("from", opts.from);
  if (opts.to) p.set("to", opts.to);
  const qs = p.toString();
  return `${STOCK_HREF}/${encodeURIComponent(itemId)}${qs ? `?${qs}` : ""}`;
}

// ——— gating ————————————————————————————————————————————————————————

/** Stock UI is shown only when the company has stock turned on (K1). */
export const stockEnabled = (company: CompanyView | undefined) =>
  company?.company.stock_enabled === true;

/**
 * What the caller's role may do with stock (UI mirror; the server enforces):
 * create items = stock:write (clerks too, ADR-0031); edit/delete items and
 * change/forget mappings = masters:write; opening stock = periods:manage;
 * reads = everyone.
 */
export function stockAccess(role: Role | null | undefined) {
  return {
    createItems: can(role, "stock:write"),
    writeItems: can(role, "masters:write"),
    setOpening: can(role, "periods:manage"),
  };
}

// ——— input checks (client gating only; the server validates) ——————————

const QTY = /^\d+(\.\d{1,3})?$/;
const RATE = /^\d+(\.\d{1,4})?$/;
const VALUE = /^\d+(\.\d{1,2})?$/;
const POSITIVE = /[1-9]/;

/** qty > 0, ≤ 3 dp */
export const isQty = (s: string) => QTY.test(s.trim()) && POSITIVE.test(s);
/** rate > 0, ≤ 4 dp */
export const isRate = (s: string) => RATE.test(s.trim()) && POSITIVE.test(s);
/** value ≥ 0, ≤ 2 dp */
export const isValue = (s: string) => VALUE.test(s.trim());
/** reorder ≥ 0, ≤ 3 dp, or blank */
export const isReorder = (s: string) => !s.trim() || QTY.test(s.trim());
/** HSN/SAC: blank, or 4/6/8 digits */
export const isHsn = (s: string) => !s.trim() || /^(\d{4}|\d{6}|\d{8})$/.test(s.trim());

/**
 * Plan 0018 E-C4: an ad-valorem cess % as typed — blank (no cess) or 0–400
 * with up to 4 decimals. The server re-validates.
 */
export const isCessRate = (s: string) => {
  const t = s.trim();
  if (!t) return true;
  if (!/^\d{1,3}(\.\d{1,4})?$/.test(t)) return false;
  const [int, frac = ""] = t.split(".");
  return Number(int) < 400 || (Number(int) === 400 && !/[1-9]/.test(frac));
};
export const CESS_PROBLEM = "Cess is a % from 0 to 400 (up to 4 decimals).";

/** A stored rate without trailing zeros ("12.0000" → "12"); "" for null. */
export const plainCess = (rate: string | null | undefined) =>
  rate ? formatQty(rate).replace(/,/g, "") : "";

// ——— item form ————————————————————————————————————————————————————

/** What the item form holds — raw text, as typed ("" = blank). */
export interface StockItemForm {
  name: string;
  unit: string;
  hsn_sac: string;
  gst_rate: string;
  reorder_level: string;
  /** "" = no group */
  group_id: string;
  /** plan 0018 E-C4: "" = no cess */
  cess_rate: string;
}

export const emptyStockItemForm = (): StockItemForm => ({
  name: "",
  unit: "NOS",
  hsn_sac: "",
  gst_rate: "18",
  reorder_level: "",
  group_id: "",
  cess_rate: "",
});

/** Trailing-zero-free reorder ("5.000" → "5") so an untouched field compares equal. */
export const stockItemForm = (i: StockItemRow): StockItemForm => ({
  name: i.name,
  unit: i.unit,
  hsn_sac: i.hsn_sac ?? "",
  gst_rate: i.gst_rate,
  reorder_level: i.reorder_level ? formatQty(i.reorder_level).replace(/,/g, "") : "",
  group_id: i.group_id ?? "",
  cess_rate: plainCess(i.cess_rate),
});

/** The first thing wrong with the form, or null (server re-validates all). */
export function stockItemProblem(form: StockItemForm): string | null {
  const name = form.name.trim();
  if (!name) return "Give the item a name.";
  if (name.length > NAME_MAX) return `Keep the name to ${NAME_MAX} characters.`;
  if (!form.gst_rate) return "Choose a GST rate.";
  if (!isHsn(form.hsn_sac)) return "HSN/SAC is 4, 6 or 8 digits.";
  if (!isCessRate(form.cess_rate)) return CESS_PROBLEM;
  if (!isReorder(form.reorder_level))
    return "Reorder level is a quantity of 0 or more (up to 3 decimals).";
  return null;
}

/** S2 body: blanks left out. */
export function stockItemInput(form: StockItemForm): StockItemInput {
  const input: StockItemInput = {
    name: form.name.trim(),
    gst_rate: form.gst_rate,
    unit: form.unit || "NOS",
  };
  if (form.hsn_sac.trim()) input.hsn_sac = form.hsn_sac.trim();
  if (form.reorder_level.trim()) input.reorder_level = form.reorder_level.trim();
  if (form.cess_rate.trim()) input.cess_rate = form.cess_rate.trim();
  if (form.group_id) {
    input.group_id = form.group_id;
    // an absent HSN would be copied from the group; the form's blank wins
    if (!input.hsn_sac) input.hsn_sac = null;
    // the same for cess: the form (pre-filled from the group) decides
    if (!input.cess_rate) input.cess_rate = null;
  }
  return input;
}

/** S3 body: only the keys that changed (a cleared HSN/reorder → null). */
export function stockItemPatch(
  original: StockItemRow,
  form: StockItemForm
): StockItemPatch {
  const before = stockItemForm(original);
  const patch: StockItemPatch = {};
  const name = form.name.trim();
  if (name !== before.name) patch.name = name;
  if (form.unit !== before.unit) patch.unit = form.unit;
  if (form.gst_rate !== before.gst_rate) patch.gst_rate = form.gst_rate;
  const hsn = form.hsn_sac.trim();
  if (hsn !== before.hsn_sac) patch.hsn_sac = hsn || null;
  const reorder = form.reorder_level.trim();
  if (reorder !== before.reorder_level) patch.reorder_level = reorder || null;
  if (form.group_id !== before.group_id) patch.group_id = form.group_id || null;
  const cess = form.cess_rate.trim();
  if (cess !== before.cess_rate) patch.cess_rate = cess || null;
  return patch;
}

// ——— opening stock editor ————————————————————————————————————————

/** One editor row — raw text as typed. */
export interface OpeningRow {
  key: string;
  stock_item_id: string;
  qty: string;
  value: string;
}

let rowSeq = 0;
export const newOpeningRow = (
  over: Partial<Omit<OpeningRow, "key">> = {}
): OpeningRow => ({
  key: `os-${++rowSeq}`,
  stock_item_id: "",
  qty: "",
  value: "",
  ...over,
});

export const openingRows = (o: OpeningStock): OpeningRow[] =>
  o.lines.map((l) =>
    newOpeningRow({ stock_item_id: l.stock_item_id, qty: l.qty, value: l.value })
  );

/** Rows with nothing chosen and nothing typed are ignored. */
const isBlank = (r: OpeningRow) => !r.stock_item_id && !r.qty.trim() && !r.value.trim();

/** The first problem with the editor rows, or null. */
export function openingProblem(rows: OpeningRow[]): string | null {
  const seen = new Set<string>();
  for (const r of rows.filter((r) => !isBlank(r))) {
    if (!r.stock_item_id) return "Choose an item on every row (or remove the row).";
    if (seen.has(r.stock_item_id)) return "Each item can appear only once.";
    seen.add(r.stock_item_id);
    if (!isQty(r.qty)) return "Quantity must be more than 0 (up to 3 decimals).";
    if (!isValue(r.value)) return "Value must be 0 or more, in rupees and paise.";
  }
  return null;
}

/** S6 PUT body: the FULL set. */
export const openingStockInput = (rows: OpeningRow[]): OpeningStockInput => ({
  lines: rows
    .filter((r) => !isBlank(r))
    .map((r) => ({
      stock_item_id: r.stock_item_id,
      qty: r.qty.trim(),
      value: r.value.trim(),
    })),
});

/**
 * The derived "rate" shown beside a row while typing (value ÷ qty, 4 dp) —
 * display only: the value is what is sent and what the books use. Exact
 * BigInt maths, half-up; null when either side is unreadable or qty is 0.
 */
export function derivedRate(qty: string, value: string): string | null {
  if (!isQty(qty) || !isValue(value)) return null;
  const scale = (s: string, dp: number) => {
    const [i, f = ""] = s.trim().split(".");
    return BigInt(i + f.padEnd(dp, "0"));
  };
  const q = scale(qty, 3); // qty × 1000
  const v = scale(value, 2); // value × 100
  // rate × 10^4 = v/100 ÷ q/1000 × 10^4 = v × 10^5 / q
  const num = v * BigInt(100000);
  const r = (num * BigInt(2) + q) / (q * BigInt(2));
  const s = r.toString().padStart(5, "0");
  return `${s.slice(0, -4)}.${s.slice(-4)}`;
}

/** Same set as the server's lines (qty/value compared as numbers). */
export function openingUnchanged(o: OpeningStock, rows: OpeningRow[]): boolean {
  const sent = openingStockInput(rows).lines;
  if (sent.length !== o.lines.length) return false;
  const n = (s: string) => {
    const g = grouped(s, true);
    return g === null ? s : g.replace(/,/g, "");
  };
  const key = (l: { stock_item_id: string; qty: string; value: string }) =>
    `${l.stock_item_id}|${n(l.qty)}|${n(l.value)}`;
  const a = sent.map(key).sort();
  const b = o.lines.map(key).sort();
  return a.every((k, i) => k === b[i]);
}
