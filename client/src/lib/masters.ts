/**
 * Pure helpers for the Masters screens (plan 0011, ADR-0029). P4: every
 * balance, position, flag and particulars string comes from the server; this
 * file only filters rows, builds links/labels and explains refusals.
 */
import { ApiError } from "@/lib/api/errors";
import type {
  AccountGroup,
  ChartLedger,
  LedgerNature,
  PartyPosition,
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
  return `/books/ledger?${p.toString()}`;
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

// ——— parties ————————————————————————————————————————————————————————

export const POSITION_LABEL: Record<PartyPosition, string> = {
  owes_us: "Owes us",
  advance_received: "Advance received",
  we_owe: "We owe them",
  advance_paid: "Advance paid",
  settled: "Settled",
};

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

/** M1/M2/M7 answered 409: the company has no financial year yet. */
export const isNoYear = (err: unknown) =>
  err instanceof ApiError && err.status === 409;
