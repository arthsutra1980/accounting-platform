import { describe, expect, it } from "vitest";

import type { Role } from "@/lib/api/auth-types";

import { can } from "./permissions";

describe("masters:write mirror (plan 0011 M10)", () => {
  const holders: Role[] = [
    "platform_admin",
    "org_admin",
    "ca_professional",
    "business_owner",
    "finance_manager",
    "accountant",
  ];
  const lacking: Role[] = ["data_entry_operator", "auditor"];

  it.each(holders)("%s may change masters", (role) => {
    expect(can(role, "masters:write")).toBe(true);
  });

  it.each(lacking)("%s may not", (role) => {
    expect(can(role, "masters:write")).toBe(false);
  });

  it("splits the accountant from the data-entry operator only on masters", () => {
    expect(can("accountant", "vouchers:write")).toBe(true);
    expect(can("data_entry_operator", "vouchers:write")).toBe(true);
    expect(can("accountant", "vouchers:post")).toBe(false);
  });
});

describe("stock:write mirror (plan 0012b)", () => {
  // data-entry operator + every masters:write role; never the auditor
  const holders: Role[] = [
    "platform_admin", "org_admin", "ca_professional", "business_owner",
    "finance_manager", "accountant", "data_entry_operator",
  ];
  it.each(holders)("%s may add items and mappings", (role) => {
    expect(can(role, "stock:write")).toBe(true);
  });
  it("the auditor may not", () => {
    expect(can("auditor", "stock:write")).toBe(false);
  });
  it("the clerk can add but not change (masters:write stays with accountants)", () => {
    expect(can("data_entry_operator", "stock:write")).toBe(true);
    expect(can("data_entry_operator", "masters:write")).toBe(false);
  });
});
