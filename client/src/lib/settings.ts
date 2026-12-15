/**
 * Pure helpers for the Settings screen (plan 0010). No balances or differences
 * are computed here — the server's K7/K8 figures are rendered as they come.
 */
import type {
  CompanyPatch,
  CompanyProfile,
  GstFilingFrequency,
  Ledger,
  OpeningBalances,
  OpeningBalancesInput,
  RegistrationType,
} from "@/lib/api/types";
import { toMoneyString } from "@/lib/entry";

export const REGISTRATION_TYPES: RegistrationType[] = [
  "Regular",
  "Composition",
  "Unregistered",
];

export const FILING_FREQUENCIES: {
  value: GstFilingFrequency;
  label: string;
}[] = [
  { value: "monthly", label: "Monthly" },
  { value: "quarterly", label: "Quarterly (QRMP)" },
];

/** The editable K2 fields, as the form holds them. */
/** The profile form; `stock_enabled` is a separate switch (plan 0013 D2). */
export type CompanyForm = Required<
  Omit<CompanyPatch, "stock_enabled" | "gst_filing_frequency">
>;
const FIELDS: (keyof CompanyForm)[] = [
  "name",
  "gstin",
  "state_code",
  "pan",
  "registration_type",
  "address",
  "pincode",
];

export const companyForm = (c: CompanyProfile): CompanyForm => ({
  name: c.name,
  gstin: c.gstin,
  state_code: c.state_code,
  pan: c.pan,
  registration_type: c.registration_type,
  address: c.address,
  pincode: c.pincode,
});

/**
 * The K2 body: only the keys that changed (trimmed; GSTIN/PAN upper-cased).
 * With a GSTIN the server derives the state, so `state_code` is left out.
 */
export function companyPatch(
  original: CompanyProfile,
  form: CompanyForm
): CompanyPatch {
  const clean: CompanyForm = {
    ...form,
    name: form.name.trim(),
    gstin: form.gstin.trim().toUpperCase(),
    pan: form.pan.trim().toUpperCase(),
    address: form.address.trim(),
    pincode: form.pincode.trim(),
  };
  const patch: CompanyPatch = {};
  for (const key of FIELDS)
    if (clean[key] !== original[key]) patch[key] = clean[key];
  if (clean.gstin) delete patch.state_code;
  return patch;
}

// ——— opening balances (K7/K8) ————————————————————————————————————————

const BALANCE_SHEET = ["asset", "liability", "equity"];
export const OPENING_DIFF_CODE = "OPENING_DIFF";

export const OPENING_GROUPS = [
  { id: "cash", label: "Cash" },
  { id: "bank", label: "Bank accounts" },
  { id: "customer", label: "Customers" },
  { id: "supplier", label: "Suppliers" },
  { id: "other", label: "Capital & other balances" },
] as const;
type OpeningGroupId = (typeof OPENING_GROUPS)[number]["id"];

const groupOf = (l: Ledger): OpeningGroupId =>
  l.kind === "cash" ||
  l.kind === "bank" ||
  l.kind === "customer" ||
  l.kind === "supplier"
    ? l.kind
    : "other";

/**
 * The ledgers an opening can carry (K8: balance-sheet only, never the
 * difference ledger), grouped for the table, by name within a group.
 */
export function openingLedgerGroups(ledgers: Ledger[], diffLedgerId: string) {
  const eligible = ledgers
    .filter(
      (l) =>
        BALANCE_SHEET.includes(l.nature) &&
        // Stock-in-Hand is set from stock items (plan 0012), never typed
        l.kind !== "stock" &&
        l.id !== diffLedgerId &&
        l.code !== OPENING_DIFF_CODE
    )
    .sort((a, b) => a.name.localeCompare(b.name));
  return OPENING_GROUPS.map((g) => ({
    ...g,
    ledgers: eligible.filter((l) => groupOf(l) === g.id),
  })).filter((g) => g.ledgers.length > 0);
}

/** What the Dr/Cr inputs hold, by ledger id — raw text, as typed. */
export type OpeningAmounts = Record<string, { debit: string; credit: string }>;

const asInput = (amount: string) => (/^0*(\.0*)?$/.test(amount) ? "" : amount);

/** The K7 line set from stock items (S8 `source`), shown read-only. */
export const isStockOpeningLine = (l: OpeningBalances["lines"][number]) =>
  l.source === "stock_items" || l.kind === "stock";

export function openingAmounts(opening: OpeningBalances): OpeningAmounts {
  // the Stock-in-Hand line is never sent back in K8 (S8: 422 if it is)
  return Object.fromEntries(
    opening.lines.filter((l) => !isStockOpeningLine(l)).map((l) => [
      l.ledger_id,
      { debit: asInput(l.debit), credit: asInput(l.credit) },
    ])
  );
}

/**
 * The K8 body (the FULL set) from the inputs, or the first problem to fix.
 * Text formatting only — totals and the difference come back from the server.
 */
export function toOpeningInput(
  amounts: OpeningAmounts,
  names: Map<string, string>
): { input: OpeningBalancesInput } | { error: string } {
  const lines: OpeningBalancesInput["lines"] = [];
  for (const [ledgerId, { debit, credit }] of Object.entries(amounts)) {
    const name = names.get(ledgerId) ?? "a ledger";
    const dr = debit.trim();
    const cr = credit.trim();
    if (!dr && !cr) continue;
    if (dr && cr)
      return { error: `${name}: enter a debit or a credit, not both.` };
    const value = toMoneyString(dr || cr);
    if (!value)
      return { error: `${name}: "${dr || cr}" is not an amount above zero.` };
    lines.push({
      ledger_id: ledgerId,
      debit: dr ? value : "0.00",
      credit: cr ? value : "0.00",
    });
  }
  return { input: { lines } };
}
