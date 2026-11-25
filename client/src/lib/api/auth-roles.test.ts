import { describe, expect, it } from "vitest";

import {
  ADMIN_ROLES,
  ASSIGNABLE_ROLES,
  ROLE_LABELS,
  type Role,
} from "./auth-types";

describe("role model", () => {
  it("labels every role", () => {
    const roles: Role[] = [
      "platform_admin",
      "org_admin",
      "ca_professional",
      "accountant",
      "business_owner",
      "finance_manager",
      "auditor",
      "data_entry_operator",
    ];
    for (const r of roles) expect(ROLE_LABELS[r]).toBeTruthy();
  });

  it("does not let admins invite other admins (least privilege)", () => {
    expect(ASSIGNABLE_ROLES).not.toContain("org_admin");
    expect(ASSIGNABLE_ROLES).not.toContain("platform_admin");
  });

  it("only org/platform admins can open admin screens", () => {
    expect(ADMIN_ROLES).toEqual(["platform_admin", "org_admin"]);
    expect(ADMIN_ROLES).not.toContain("accountant");
  });
});
