/**
 * TEST FIXTURE ONLY — plan 0016 Fixture S in the C1 / C2 / M2 shapes after the
 * backend move (ADR-0036): the control and party ledgers sit in the built-in
 * Sundry sub-groups.
 */
import type { AccountGroup, Ledger, PartiesList, PartyRow } from "@/lib/api/types";
import { withGroupDefaults } from "@/test/fixtures/account-groups";

export const S_GROUPS: AccountGroup[] = withGroupDefaults([
  { id: "g-ca", parent_id: null, name: "Current Assets", nature: "asset", is_system: true },
  { id: "g-cl", parent_id: null, name: "Current Liabilities", nature: "liability", is_system: true },
  { id: "g-deb", parent_id: "g-ca", name: "Sundry Debtors", nature: "asset", is_system: true, locked_children: true },
  { id: "g-cred", parent_id: "g-cl", name: "Sundry Creditors", nature: "liability", is_system: true, locked_children: true },
  { id: "g-tax", parent_id: "g-cl", name: "Duties & Taxes", nature: "liability", is_system: true },
]);

const ledger = (
  id: string,
  name: string,
  account_group_id: string,
  group_name: string,
  extra: Partial<Ledger> = {}
): Ledger => ({
  id,
  name,
  account_group_id,
  group_name,
  code: null,
  party_id: null,
  is_system: false,
  nature: account_group_id === "g-ca" || account_group_id === "g-deb" ? "asset" : "liability",
  kind: "other",
  ...extra,
});

export const S_LEDGERS: Ledger[] = [
  ledger("l-debtors", "Sundry Debtors", "g-deb", "Sundry Debtors", {
    code: "SUNDRY_DEBTORS",
    is_system: true,
    kind: "customer",
  }),
  ledger("l-creditors", "Sundry Creditors", "g-cred", "Sundry Creditors", {
    code: "SUNDRY_CREDITORS",
    is_system: true,
    kind: "supplier",
  }),
  ledger("l-abc", "ABC Retailers", "g-deb", "Sundry Debtors", {
    party_id: "p-abc",
    kind: "customer",
  }),
  ledger("l-narsingh", "Narsingh Prasad Bishnu Prasad", "g-cred", "Sundry Creditors", {
    party_id: "p-narsingh",
    kind: "supplier",
  }),
  ledger("l-vijay", "Vijay Traders", "g-cred", "Sundry Creditors", {
    party_id: "p-vijay",
    kind: "supplier",
  }),
  ledger("l-deposit", "Office Deposit", "g-ca", "Current Assets"),
  ledger("l-cgst", "Input CGST", "g-tax", "Duties & Taxes", { kind: "tax" }),
];

const party = (
  id: string,
  name: string,
  closing_net: string,
  position: PartyRow["position"],
  gstin: string | null = null
): PartyRow => ({
  party_id: `p-${id}`,
  ledger_id: `l-${id}`,
  name,
  gstin,
  state_code: "27",
  state_name: "Maharashtra",
  pan: null,
  address: null,
  pincode: null,
  registration_type: "Unregistered",
  closing_net,
  position,
  can_delete: false,
});

export const S_PARTIES: PartiesList = {
  fy_id: "fy-1",
  customers: [party("abc", "ABC Retailers", "2360.00", "owes_us")],
  // deliberately not in name order
  suppliers: [
    party("vijay", "Vijay Traders", "320.00", "advance_paid", "27AAAAA0000A1Z5"),
    party("narsingh", "Narsingh Prasad Bishnu Prasad", "-700.00", "we_owe"),
  ],
};
