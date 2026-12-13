/**
 * The inbox review checklist (plan 0019, ADR-0040): the server's exceptions,
 * regrouped by cause and worded plainly. Presentation only: the server's codes
 * and severities stand, and it alone decides what blocks posting. An unknown
 * code still shows, with the server's own message.
 */
import type { Exception_, Severity } from "@/lib/api/types";

/** An OCR editor control, by its input `name`. */
export type EditField =
  | "direction"
  | "invoice_number"
  | "invoice_date"
  | "party_gstin"
  | "party_state_code"
  | "party_pincode"
  | "place_of_supply_code"
  | "total"
  | "taxable"
  | "gst-0"
  | "item-0";

export type Action =
  | { kind: "edit"; field: EditField; label: string }
  | { kind: "discard"; label: string }
  | { kind: "add-lines"; label: string };

export interface Row {
  key: string;
  title: string;
  detail: string;
  /** every server code this row stands for; the first is the main one */
  codes: string[];
  severity: Severity;
  actions: Action[];
}

/** The root cause behind several symptoms. */
export interface Note {
  title: string;
  detail: string;
  codes: string[];
}

export interface ReviewIssues {
  rootCause?: Note;
  /** errors: posting is refused while any remains */
  fix: Row[];
  /** warnings */
  check: Row[];
  /** info, and gaps that only affect the GST reports */
  optional: Row[];
}

export interface ReviewContext {
  companyGstin?: string;
  /** plan 0015: another company of the org whose GSTIN is on the invoice */
  matchingCompany?: { name: string } | null;
  /**
   * The reading's own fields, so TAXABILITY_UNDETERMINED can name the input
   * that is actually missing (the server raises it for any of the three).
   * Left out, the row falls back to place of supply.
   */
  reading?: {
    direction: string;
    place_of_supply_code: string;
    party_state_code: string;
  };
}

type Copy = Pick<Row, "title" | "detail"> & { actions?: Action[] };

const edit = (field: EditField, label: string): Action => ({
  kind: "edit",
  field,
  label,
});
const DISCARD: Action = { kind: "discard", label: "Discard" };
const ADD_LINES: Action = { kind: "add-lines", label: "Add line items" };

const PLACE_OF_SUPPLY: Copy = {
  title: "Place of supply is missing",
  detail: "Needed to choose CGST + SGST or IGST.",
  actions: [edit("place_of_supply_code", "Set place of supply")],
};
const DIRECTION_UNSET: Copy = {
  title: "Sale or purchase isn't set",
  detail: "Needed to choose CGST + SGST or IGST.",
  actions: [edit("direction", "Set sale or purchase")],
};
const PARTY_STATE_MISSING: Copy = {
  title: "Party state is missing",
  detail: "Needed to choose CGST + SGST or IGST.",
  actions: [edit("party_state_code", "Set party state")],
};

/**
 * Why the server couldn't tell intra- from inter-state (classify.py
 * `_determine_nature`): no direction, else neither party state nor place of
 * supply to compare with the company's state.
 */
type TaxabilityCause = "direction" | "place_of_supply" | "party_state";
function taxabilityCause(
  exceptions: Exception_[],
  ctx: ReviewContext
): TaxabilityCause {
  const r = ctx.reading;
  if (!r) return "place_of_supply";
  if (r.direction !== "sale" && r.direction !== "purchase") return "direction";
  if (
    !r.place_of_supply_code ||
    exceptions.some((e) => e.code === "INVALID_PLACE_OF_SUPPLY")
  )
    return "place_of_supply";
  return "party_state";
}

function companyNotOnInvoice(e: Exception_, ctx: ReviewContext): Copy {
  const other = ctx.matchingCompany?.name;
  const elsewhere = other
    ? `It looks like ${other}'s invoice. Discard it here and upload it under ${other}.`
    : null;
  if (e.severity !== "error") {
    const booked = /booked as (\w+)/.exec(e.message)?.[1];
    return {
      title: "Your company's GSTIN isn't on this invoice",
      detail:
        elsewhere ??
        (booked
          ? `Booked as ${booked} because a reviewer chose it.`
          : e.message),
    };
  }
  const own =
    ctx.companyGstin || /GSTIN \(([0-9A-Z]{15})\)/.exec(e.message)?.[1];
  const printed = /\(it shows ([^)]+)\)/.exec(e.message)?.[1];
  return {
    title: "This invoice may belong to another company",
    detail:
      elsewhere ??
      (own && printed
        ? `Your GSTIN (${own}) isn't on it; it shows ${printed}.`
        : e.message),
    actions: [DISCARD, edit("direction", "It's mine, set sale or purchase")],
  };
}

function incompleteParty(e: Exception_): Copy {
  const found = /^(Supplier|Consignee\/Buyer) (.+?) not found/.exec(e.message);
  const party = found?.[1] === "Consignee/Buyer" ? "Buyer" : "Supplier";
  const gaps = found?.[2].toLowerCase().split(", ") ?? [];
  const actions: Action[] = [];
  if (gaps.includes("state"))
    actions.push(edit("party_state_code", "Set party state"));
  if (gaps.includes("pincode"))
    actions.push(edit("party_pincode", "Add pincode"));
  const list =
    gaps.length > 1
      ? `${gaps.slice(0, -1).join(", ")} and ${gaps.at(-1)}`
      : gaps[0];
  return {
    title: list
      ? `${party} ${list} ${gaps.length > 1 ? "are" : "is"} missing`
      : "Party details are incomplete",
    detail:
      "The voucher posts; GSTR-1 and 3B mark it uncertain until this is filled.",
    actions,
  };
}

const COPY: Record<string, (e: Exception_, ctx: ReviewContext) => Copy> = {
  COMPANY_GST_INVALID: () => ({
    title: "Your company's GSTIN is invalid",
    detail: "Correct it in Settings, under Company.",
  }),
  COMPANY_REG_TYPE_MISSING: () => ({
    title: "Your company's GST registration type is missing",
    detail: "Set it in Settings, under Company.",
  }),
  COMPANY_NOT_ON_INVOICE: companyNotOnInvoice,
  INVALID_PARTY_GSTIN: (e) =>
    e.severity === "error"
      ? {
          title: "The party GSTIN is not valid",
          detail: "Check it against the bill and correct it.",
          actions: [edit("party_gstin", "Correct GSTIN")],
        }
      : {
          title: "No party GSTIN on this invoice",
          detail:
            "The party is treated as unregistered. Add the GSTIN if the bill shows one.",
          actions: [edit("party_gstin", "Add GSTIN")],
        },
  INVALID_PLACE_OF_SUPPLY: () => PLACE_OF_SUPPLY,
  TAXABILITY_UNDETERMINED: (_e, ctx) =>
    ({
      direction: DIRECTION_UNSET,
      place_of_supply: PLACE_OF_SUPPLY,
      party_state: PARTY_STATE_MISSING,
    })[taxabilityCause([], ctx)], // alone in its row: no INVALID_PLACE_OF_SUPPLY
  MISSING_INVOICE_NUMBER: () => ({
    title: "Invoice number is missing",
    detail: "Type it as printed on the bill.",
    actions: [edit("invoice_number", "Add invoice number")],
  }),
  MISSING_INVOICE_DATE: () => ({
    title: "Invoice date is missing",
    detail: "Pick the date printed on the bill.",
    actions: [edit("invoice_date", "Set date")],
  }),
  DUPLICATE_DOCUMENT: (e) => {
    const file = /already uploaded as '(.+)'\./.exec(e.message)?.[1];
    return {
      title: "This invoice was already uploaded",
      detail: file
        ? `It matches ${file}. Discard this copy, or correct the invoice number if it was misread.`
        : e.message,
      actions: [DISCARD, edit("invoice_number", "Correct invoice number")],
    };
  },
  MISSING_TAXABLE_VALUE: () => ({
    title: "Taxable value is missing",
    detail: "The GSTR-2A row has no readable taxable value.",
    actions: [edit("taxable", "Add taxable value")],
  }),
  GST_RATE_MISMATCH: () => ({
    title: "GST rate differs from the HSN summary",
    detail: "The line rate is used. Check it against the bill.",
    actions: [edit("gst-0", "Check rates")],
  }),
  WRONG_TAX_HEAD: (e) => ({
    title: "The invoice charges the wrong tax type",
    detail: /charges IGST/.test(e.message)
      ? "It charges IGST on a supply within the state. CGST + SGST will be posted; confirm with the supplier."
      : /charges CGST/.test(e.message)
        ? "It charges CGST + SGST on a supply between states. IGST will be posted; confirm with the supplier."
        : e.message,
    actions: [edit("place_of_supply_code", "Check place of supply")],
  }),
  GST_MISMATCH: (e) => {
    const m = /Printed GST ([\d.]+) differs from taxable x rate ([\d.]+)/.exec(
      e.message
    );
    return {
      title: "GST doesn't match the printed amount",
      detail: m
        ? `Printed GST is ${m[1]}; taxable × rate gives ${m[2]}. The computed figure is used.`
        : "The computed GST is used. Check the rates and taxable values.",
      actions: [edit("gst-0", "Check rates")],
    };
  },
  TOTAL_MISMATCH: (e) => {
    const m = /total ([\d.]+) differs from computed taxable\+GST ([\d.]+)/.exec(
      e.message
    );
    return {
      title: "Total doesn't match taxable plus GST",
      detail: m
        ? `Printed total is ${m[1]}; taxable plus GST is ${m[2]}. Check quantities and rates.`
        : "Check quantities, rates and the total.",
      actions: [edit("total", "Check total")],
    };
  },
  BLOCKED_ITC: (e) => ({
    title: "Input tax credit is blocked",
    detail: e.message,
  }),
  // normally the root cause (below); this is its "check" row
  NO_LINE_ITEMS: () => ({
    title: "Add line items",
    detail: "Enter each item from the bill with its quantity, rate and GST %.",
    actions: [ADD_LINES],
  }),
  INCOMPLETE_GSTR_PARTY_DETAILS: incompleteParty,
  STOCK_UNIT_CONFLICT: () => ({
    title: "One stock item has two units",
    detail:
      "The same item is measured differently across these invoices. Make the units match so Tally accepts both.",
  }),
  DUPLICATE_INVOICE: () => ({
    title: "Invoice number repeats for this party",
    detail:
      "Another file in this upload has the same number. Check it isn't the same bill.",
    actions: [edit("invoice_number", "Check number")],
  }),
  REVERSE_CHARGE: () => ({
    title: "Reverse charge applies",
    detail:
      "GSTR-2A marks this supply as reverse charge, so the tax is yours to pay. Check the posting.",
  }),
  LLM_READ_UNAVAILABLE: () => ({
    title: "Read by the backup reader",
    detail:
      "Check the line items and taxable value against the bill, or run the reading again.",
    actions: [edit("item-0", "Check lines")],
  }),
  NEGATIVE_STOCK_POSSIBLE: () => ({
    title: "Stock may go negative",
    detail:
      "If these items were bought under other names, map them to each other in Tally.",
  }),
};

/** Symptoms that unread line items explain. */
const FROM_UNREAD_LINES = ["NO_LINE_ITEMS", "TOTAL_MISMATCH", "GST_MISMATCH"];
/**
 * The row a TAXABILITY_UNDETERMINED joins: with no direction it belongs to the
 * wrong-company row when there is one (its "It's mine, set sale or purchase"
 * is the fix), else it stands alone; with no place of supply it joins that row.
 */
function taxabilityGroup(
  exceptions: Exception_[],
  ctx: ReviewContext
): string {
  const has = (code: string) => exceptions.some((e) => e.code === code);
  const cause = taxabilityCause(exceptions, ctx);
  if (cause === "direction")
    return has("COMPANY_NOT_ON_INVOICE")
      ? "COMPANY_NOT_ON_INVOICE"
      : "TAXABILITY_UNDETERMINED";
  if (cause === "place_of_supply") return "INVALID_PLACE_OF_SUPPLY";
  return "TAXABILITY_UNDETERMINED";
}
const RANK: Record<Severity, number> = { error: 2, warning: 1, info: 0 };

export function buildReviewIssues(
  exceptions: Exception_[],
  ctx: ReviewContext = {}
): ReviewIssues {
  const out: ReviewIssues = { fix: [], check: [], optional: [] };
  const linesUnread = exceptions.some((e) => e.code === "NO_LINE_ITEMS");
  let rest = exceptions;

  if (linesUnread) {
    const symptoms = exceptions.filter((e) =>
      FROM_UNREAD_LINES.includes(e.code)
    );
    out.rootCause = {
      title: "The total was read, but not the line items",
      detail:
        symptoms.length > 1
          ? "So taxable value and GST don't match the printed figures. Add the items and these clear."
          : "Add the items so taxable value and GST can be checked.",
      codes: [...new Set(symptoms.map((e) => e.code))],
    };
    // an error among the symptoms (none today) keeps its own blocking row
    rest = exceptions.filter(
      (e) =>
        e.severity === "error" ||
        !FROM_UNREAD_LINES.includes(e.code) ||
        e.code === "NO_LINE_ITEMS"
    );
  }

  const groups = new Map<string, Exception_[]>();
  rest.forEach((e, i) => {
    // unknown codes are never folded together: each message is its own news
    const key = !COPY[e.code]
      ? `${e.code}-${i}`
      : e.code === "TAXABILITY_UNDETERMINED"
        ? taxabilityGroup(rest, ctx)
        : e.code;
    groups.set(key, [...(groups.get(key) ?? []), e]);
  });

  for (const [key, group] of groups) {
    // the row's own code speaks for it (a merged-in symptom never retitles it)
    const main =
      group.find((e) => e.code === key) ??
      group.reduce((a, b) => (RANK[b.severity] > RANK[a.severity] ? b : a));
    const worst = group.reduce((a, b) =>
      RANK[b.severity] > RANK[a.severity] ? b : a
    ).severity;
    const copy = COPY[main.code]?.(main, ctx) ?? {
      title: "Check this invoice",
      detail: main.message,
    };
    const row: Row = {
      key,
      title: copy.title,
      detail: copy.detail,
      codes: [...new Set(group.map((e) => e.code))],
      severity: worst,
      actions: copy.actions ?? [],
    };
    if (worst !== "error" && main.code === "INCOMPLETE_GSTR_PARTY_DETAILS")
      out.optional.push(row);
    else if (worst === "error") out.fix.push(row);
    else if (worst === "warning") out.check.push(row);
    else out.optional.push(row);
  }
  return out;
}
