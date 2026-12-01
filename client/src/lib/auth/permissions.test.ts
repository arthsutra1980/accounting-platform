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
