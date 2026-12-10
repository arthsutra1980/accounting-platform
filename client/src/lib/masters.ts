/**
 * Pure helpers for the Masters screens (plan 0011, ADR-0029). P4: every
 * balance, position, flag and particulars string comes from the server; this
 * file only filters rows, builds links/labels and explains refusals.
 */
import { ApiError } from "@/lib/api/errors";
import type {
  AccountGroup,
  ChartLedger,
  Ledger,
  LedgerNature,
  PartyInput,
  PartyPatch,
  PartyPosition,
  PartyRow,
  RegistrationType,
  StatementRow,
} from "@/lib/api/types";

// ——— chart of accounts ——————————————————————————————————————————————

export const NATURE_CHIPS: { value: LedgerNature | "all"; label: string }[] = [
  { value: "all", label: "All" },
  { value: "asset", label: "Asset" },
  { value: "liability", label: "Liability" },
  { value: "equity", label: "Equity" },
  { value: "income", label: "Income" },
  { value: "expense", label: "Expense" },
];

export const NATURE_LABEL: Record<LedgerNature, string> = {
  asset: "Asset",
  liability: "Liability",
  equity: "Equity",
  income: "Income",
  expense: "Expense",
};

const norm = (s: string) => s.trim().toLowerCase();

/** The rows to show, in the server's order: nature chip + name/group search. */
export function filterChart(
  ledgers: ChartLedger[],
  nature: LedgerNature | "all",
  query: string
): ChartLedger[] {
  const q = norm(query);
  return ledgers.filter(
    (l) =>
      (nature === "all" || l.nature === nature) &&
      (!q ||
        norm(l.name).includes(q) ||
        norm(l.group_name).includes(q) ||
        norm(l.code ?? "").includes(q))
  );
}

/** Ledger statement link (M7 screen); FY / dates only when given. */
export function statementHref(
  ledgerId: string,
  opts: { fy?: string | null; from?: string | null; to?: string | null } = {}
): string {
  const p = new URLSearchParams({ ledger: ledgerId });
  if (opts.fy) p.set("fy", opts.fy);
  if (opts.from) p.set("from", opts.from);
  if (opts.to) p.set("to", opts.to);
  return `/masters/ledger?${p.toString()}`;
}

// ——— account groups ——————————————————————————————————————————————————

export interface GroupOption {
  group: AccountGroup;
  depth: number;
  /** "Current Assets › Cash-in-Hand" */
  path: string;
}

const NATURE_ORDER: LedgerNature[] = [
  "asset",
  "liability",
  "equity",
  "income",
  "expense",
];

/**
 * C2 groups as a tree for a picker: by nature, then parents before their
 * children (alphabetical among siblings). A cycle or orphan is shown at root.
 */
export function groupTree(groups: AccountGroup[]): GroupOption[] {
  const ids = new Set(groups.map((g) => g.id));
  const children = new Map<string | null, AccountGroup[]>();
  for (const g of groups) {
    const parent = g.parent_id && ids.has(g.parent_id) ? g.parent_id : null;
    children.set(parent, [...(children.get(parent) ?? []), g]);
  }
  const out: GroupOption[] = [];
  const seen = new Set<string>();
  const walk = (parent: string | null, depth: number, path: string) => {
    const kids = [...(children.get(parent) ?? [])].sort(
      (a, b) =>
        (depth === 0
          ? NATURE_ORDER.indexOf(a.nature) - NATURE_ORDER.indexOf(b.nature)
          : 0) || a.name.localeCompare(b.name)
    );
    for (const g of kids) {
      if (seen.has(g.id)) continue;
      seen.add(g.id);
      const p = path ? `${path} › ${g.name}` : g.name;
      out.push({ group: g, depth, path: p });
      walk(g.id, depth + 1, p);
    }
  };
  walk(null, 0, "");
  for (const g of groups)
    if (!seen.has(g.id)) out.push({ group: g, depth: 0, path: g.name });
  return out;
}

/** A group's id and the ids of everything under it. */
export function subtreeIds(
  rootId: string,
  groups: { id: string; parent_id: string | null }[]
): Set<string> {
  const ids = new Set([rootId]);
  for (let grew = true; grew; ) {
    grew = false;
    for (const g of groups)
      if (g.parent_id && ids.has(g.parent_id) && !ids.has(g.id)) {
        ids.add(g.id);
        grew = true;
      }
  }
  return ids;
}

/**
 * Where G3 lets a group move: not itself or below it, not a group that can't
 * have sub-groups, and not where it already is.
 */
export function moveTargets(
  group: AccountGroup,
  groups: AccountGroup[]
): GroupOption[] {
  const below = subtreeIds(group.id, groups);
  return groupTree(groups).filter(
    (o) =>
      !below.has(o.group.id) &&
      !o.group.locked_children &&
      o.group.id !== group.parent_id
  );
}

/** Why a G1 row's action is off (mirrors G2–G4; the server enforces). */
export const groupBlocked = {
  newChild: (g: AccountGroup) =>
    g.locked_children ? `${g.name} can't have sub-groups` : null,
  move: (g: AccountGroup) =>
    g.used ? `${g.name} has posted entries under it; it can't be moved` : null,
  remove: (g: AccountGroup) =>
    g.ledger_count > 0 || g.child_count > 0
      ? "Move or delete its ledgers and sub-groups first"
      : null,
};

/** A group's name and its ancestors' names. */
function lineage(groupId: string, groups: AccountGroup[]): string[] {
  const byId = new Map(groups.map((g) => [g.id, g]));
  const names: string[] = [];
  for (let at = byId.get(groupId), hops = 0; at && hops < 20; hops++) {
    names.push(at.name);
    at = at.parent_id ? byId.get(at.parent_id) : undefined;
  }
  return names;
}

/**
 * The note a create/move dialog shows for the target group (ADR-0028 cash
 * rule; the server decides the kind and enforces it — this only explains).
 */
export function groupWarning(
  groupId: string,
  groups: AccountGroup[]
): string | null {
  const names = lineage(groupId, groups);
  if (names.includes("Cash-in-Hand"))
    return "Ledgers under Cash-in-Hand are cash: a posting that would take one below zero is refused (it can't go below zero).";
  if (names.includes("Bank Accounts"))
    return "Ledgers under Bank Accounts are banks: a posting that takes one into overdraft only warns.";
  if (names.includes("Sundry Debtors") || names.includes("Sundry Creditors"))
    return "Customers and suppliers are parties — add them from Parties so they get a GSTIN and state.";
  return null;
}

// ——— party sub-groups (ADR-0036) ——————————————————————————————————————

/** The built-in party-only sub-groups: their control ledger and M2 list. */
export const PARTY_SUBGROUPS = [
  { name: "Sundry Debtors", code: "SUNDRY_DEBTORS", list: "customers", noun: "customers" },
  { name: "Sundry Creditors", code: "SUNDRY_CREDITORS", list: "suppliers", noun: "suppliers" },
] as const;

export const isPartySubgroup = (g: AccountGroup) =>
  g.is_system && PARTY_SUBGROUPS.some((s) => s.name === g.name);

/** A party ledger or a Sundry control ledger: reached through its sub-group. */
export const isPartySideLedger = (l: Ledger) =>
  !!l.party_id || PARTY_SUBGROUPS.some((s) => s.code === l.code);

/** The statement picker's value for a sub-group. */
export const groupValue = (groupId: string) => `group:${groupId}`;

export interface PickerGroup {
  label: string;
  options: { value: string; label: string }[];
}

/**
 * The statement picker: ledgers by direct group name, then name. Parties and
 * the control ledgers are left out; each sub-group is one option under its
 * parent (after that group's own ledgers).
 */
export function statementPicker(
  ledgers: Ledger[],
  groups: AccountGroup[]
): PickerGroup[] {
  const by = new Map<string, PickerGroup["options"]>();
  const add = (label: string, option: PickerGroup["options"][number]) =>
    by.set(label, [...(by.get(label) ?? []), option]);
  for (const l of [...ledgers].sort((a, b) => a.name.localeCompare(b.name)))
    if (!isPartySideLedger(l)) add(l.group_name, { value: l.id, label: l.name });
  for (const sub of PARTY_SUBGROUPS) {
    const g = groups.find((x) => x.is_system && x.name === sub.name);
    const parent = g && groups.find((x) => x.id === g.parent_id);
    if (g && parent)
      add(parent.name, { value: groupValue(g.id), label: `${g.name} ›` });
  }
  return [...by.entries()]
    .sort(([a], [b]) => a.localeCompare(b))
    .map(([label, options]) => ({ label, options }));
}

// ——— parties ————————————————————————————————————————————————————————

export const POSITION_LABEL: Record<PartyPosition, string> = {
  owes_us: "Owes us",
  advance_received: "Advance received",
  we_owe: "We owe them",
  advance_paid: "Advance paid",
  settled: "Settled",
};

/** What the party form holds — raw text, as typed ("" = blank). */
export interface PartyForm {
  name: string;
  gstin: string;
  state_code: string;
  pan: string;
  address: string;
  pincode: string;
  /** "" = let the server decide (M5 default) */
  registration_type: RegistrationType | "";
  /** suppliers (plan 0018 E-C4): usually under reverse charge */
  reverse_charge_default: boolean;
}

export const emptyPartyForm = (): PartyForm => ({
  name: "",
  gstin: "",
  state_code: "",
  pan: "",
  address: "",
  pincode: "",
  registration_type: "",
  reverse_charge_default: false,
});

export const partyForm = (p: PartyRow): PartyForm => ({
  name: p.name,
  gstin: p.gstin ?? "",
  state_code: p.state_code,
  pan: p.pan ?? "",
  address: p.address ?? "",
  pincode: p.pincode ?? "",
  registration_type: (p.registration_type as RegistrationType) ?? "",
  reverse_charge_default: !!p.reverse_charge_default,
});

/** GSTIN as the server normalises it: no spaces, upper-case. */
export const cleanGstin = (s: string) => s.replace(/\s+/g, "").toUpperCase();

function cleaned(form: PartyForm): PartyForm {
  return {
    ...form,
    name: form.name.trim(),
    gstin: cleanGstin(form.gstin),
    pan: form.pan.trim().toUpperCase(),
    address: form.address.trim(),
    pincode: form.pincode.trim(),
  };
}

/**
 * The M5 body: blanks left out; with a GSTIN the server derives the state, so
 * `state_code` is sent only without one. The server validates everything.
 */
export function partyInput(
  type: PartyInput["party_type"],
  form: PartyForm
): PartyInput {
  const c = cleaned(form);
  const input: PartyInput = { party_type: type, name: c.name };
  if (c.gstin) input.gstin = c.gstin;
  else if (c.state_code) input.state_code = c.state_code;
  if (c.pan) input.pan = c.pan;
  if (c.address) input.address = c.address;
  if (c.pincode) input.pincode = c.pincode;
  if (c.registration_type) input.registration_type = c.registration_type;
  if (type === "supplier" && c.reverse_charge_default)
    input.reverse_charge_default = true;
  return input;
}

/**
 * The M6 body: only the keys that changed (a cleared GSTIN is sent as "").
 * With a GSTIN the state follows it, so `state_code` is left out.
 */
export function partyPatch(original: PartyRow, form: PartyForm): PartyPatch {
  const before = partyForm(original);
  const c = cleaned(form);
  const patch: PartyPatch = {};
  if (c.name !== before.name) patch.name = c.name;
  if (c.gstin !== before.gstin) patch.gstin = c.gstin;
  if (!c.gstin && c.state_code !== before.state_code)
    patch.state_code = c.state_code;
  if (c.pan !== before.pan) patch.pan = c.pan;
  if (c.address !== before.address) patch.address = c.address;
  if (c.pincode !== before.pincode) patch.pincode = c.pincode;
  if (c.registration_type && c.registration_type !== before.registration_type)
    patch.registration_type = c.registration_type;
  if (c.reverse_charge_default !== before.reverse_charge_default)
    patch.reverse_charge_default = c.reverse_charge_default;
  return patch;
}

/** Client search over the parties on screen (name, GSTIN). */
export function filterParties(rows: PartyRow[], query: string): PartyRow[] {
  const q = norm(query);
  return rows
    .filter((p) => !q || [p.name, p.gstin ?? ""].some((s) => norm(s).includes(q)))
    .sort((a, b) => a.name.localeCompare(b.name));
}

// ——— statement ——————————————————————————————————————————————————————

/** Client search over the rows on screen (voucher no, narration, particulars). */
export function filterStatementRows(
  rows: StatementRow[],
  query: string
): StatementRow[] {
  const q = norm(query);
  if (!q) return rows;
  return rows.filter((r) =>
    [r.voucher_number, r.narration ?? "", r.particulars, r.voucher_type].some(
      (s) => norm(s).includes(q)
    )
  );
}

// ——— refusals ———————————————————————————————————————————————————————

export type Outcome<T> =
  | { kind: "done"; value: T }
  | { kind: "refused"; message: string };

/**
 * A Masters 403/404/409/422 is a normal answer shown inline: the server's
 * text `detail` when it has one (domain messages are user-safe), else the
 * friendly message (e.g. a stale role's 403, a pydantic 422).
 */
export function mastersRefusal(err: unknown): string | null {
  if (!(err instanceof ApiError) || ![403, 404, 409, 422].includes(err.status))
    return null;
  if (err.status === 403)
    return "Your role can't change masters any more. Ask an admin, or reload to see your current access.";
  return typeof err.detail === "string" ? err.detail : err.message;
}

export async function withMastersReason<T>(
  call: Promise<T>
): Promise<Outcome<T>> {
  try {
    return { kind: "done", value: await call };
  } catch (err) {
    const message = mastersRefusal(err);
    if (message === null) throw err;
    return { kind: "refused", message };
  }
}

/**
 * Why a statement can't be shown, when the server said (404 unknown ledger,
 * 422 dates / too many rows); null for other failures (retry panel).
 */
export function statementRefusal(err: unknown): string | null {
  if (!(err instanceof ApiError) || ![404, 422].includes(err.status))
    return null;
  return typeof err.detail === "string" ? err.detail : err.message;
}

/** The statement's URL state (`/masters/ledger?ledger=&group=&fy=&from=&to=`). */
export interface StatementParams {
  ledger: string;
  /** a party sub-group's id; its parties are listed while `ledger` is "" */
  group: string;
  fy: string;
  from: string;
  to: string;
}

const ISO = /^\d{4}-\d{2}-\d{2}$/;

export function readStatementParams(p: {
  get(key: string): string | null;
}): StatementParams {
  const date = (k: string) => {
    const v = p.get(k) ?? "";
    return ISO.test(v) ? v : "";
  };
  return {
    ledger: p.get("ledger") ?? "",
    group: p.get("group") ?? "",
    fy: p.get("fy") ?? "",
    from: date("from"),
    to: date("to"),
  };
}

/** The query string the statement's state is written as; blanks left out. */
export function statementQuery(params: StatementParams): string {
  const q = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v) q.set(k, v);
  return q.toString();
}

/** M1/M2/M7 answered 409: the company has no financial year yet. */
export const isNoYear = (err: unknown) =>
  err instanceof ApiError && err.status === 409;
