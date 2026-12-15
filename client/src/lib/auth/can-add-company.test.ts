import { describe, expect, it } from "vitest";

import type { Role } from "@/lib/api/auth-types";

import { canAddCompany } from "./permissions";

describe("canAddCompany (plan 0020)", () => {
  it.each(["platform_admin", "org_admin", "business_owner"] as Role[])(
    "an org-wide %s may add one",
    (role) => expect(canAddCompany({ role })).toBe(true)
  );

  it.each([
    "ca_professional",
    "accountant",
    "finance_manager",
    "auditor",
    "data_entry_operator",
  ] as Role[])("an org-wide %s may not", (role) =>
    expect(canAddCompany({ role })).toBe(false)
  );

  it("no org-wide membership (null role) or no org → no", () => {
    expect(canAddCompany({ role: null })).toBe(false);
    expect(canAddCompany(null)).toBe(false);
    expect(canAddCompany(undefined)).toBe(false);
  });
});
