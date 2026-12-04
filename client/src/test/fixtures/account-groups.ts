/**
 * TEST FIXTURE ONLY — plan 0015 contract v1 (G1) shapes.
 */
import type { AccountGroup, LedgerNature } from "@/lib/api/types";

type C2Group = Pick<
  AccountGroup,
  "id" | "parent_id" | "name" | "nature" | "is_system"
> &
  Partial<AccountGroup>;

/** Older C2 fixtures plus G1's additive fields, empty and unused. */
export const withGroupDefaults = (groups: C2Group[]): AccountGroup[] =>
  groups.map((g) => ({
    ledger_count: 0,
    child_count: 0,
    used: false,
    locked_children: false,
    ...g,
  }));

const group = (
  id: string,
  parent_id: string | null,
  name: string,
  nature: LedgerNature,
  extra: Partial<AccountGroup> = {}
) => ({ id, parent_id, name, nature, is_system: parent_id === null, ...extra });

/**
 * A G1 tree: built-ins (one that can't have sub-groups), an empty user group,
 * a used user group with a child and a ledger, and one holding only a ledger.
 */
export const G1_GROUPS: AccountGroup[] = withGroupDefaults([
  group("g-ca", null, "Current Assets", "asset", { child_count: 1 }),
  group("g-cash", "g-ca", "Cash-in-Hand", "asset", {
    is_system: true,
    locked_children: true,
    ledger_count: 1,
  }),
  group("g-indirect", null, "Indirect Expenses", "expense", { child_count: 2 }),
  group("g-branch", "g-indirect", "Branch Expenses", "expense", {
    used: true,
    child_count: 1,
    ledger_count: 2,
  }),
  group("g-rent", "g-branch", "Branch Rents", "expense"),
  group("g-travel", "g-indirect", "Travel", "expense", { ledger_count: 1 }),
]);
