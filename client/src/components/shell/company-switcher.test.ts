import { describe, expect, it } from "vitest";

import { autoPickCompanyId } from "./company-switcher";
import type { CompanyRef } from "@/lib/api/auth-types";

const co = (id: string): CompanyRef => ({
  id,
  name: `Company ${id}`,
  role: "org_admin",
});

describe("autoPickCompanyId — single-company persist", () => {
  it("auto-picks the sole company when none is active", () => {
    // org-admin logs in org-scoped (no active company); one company → no click
    expect(autoPickCompanyId([co("c1")], false)).toBe("c1");
  });

  it("requires an explicit pick when the org has more than one company", () => {
    expect(autoPickCompanyId([co("c1"), co("c2")], false)).toBeNull();
  });

  it("does nothing when a company is already active", () => {
    expect(autoPickCompanyId([co("c1")], true)).toBeNull();
    expect(autoPickCompanyId([co("c1"), co("c2")], true)).toBeNull();
  });

  it("does nothing when the org has no companies", () => {
    expect(autoPickCompanyId([], false)).toBeNull();
  });
});
