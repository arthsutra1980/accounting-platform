import { beforeEach, describe, expect, it } from "vitest";

import { authMock } from "./auth-mock";
import { ApiError } from "./errors";

/**
 * Exercises the onboarding → invite → accept → revoke → switch → scoping state
 * machine that the UI drives through this adapter (F5.1). This is the same code
 * path the real screens call; only the transport changes when the backend lands.
 */
beforeEach(() => authMock.reset());

describe("auth mock — session", () => {
  it("rejects /me before sign-in with 401", async () => {
    await expect(authMock.me()).rejects.toMatchObject({
      status: 401,
    } satisfies Partial<ApiError>);
  });

  it("returns a user with no org after sign-in (→ onboarding)", async () => {
    authMock.signIn();
    const me = await authMock.me();
    expect(me.user.email).toBeTruthy();
    expect(me.orgs).toHaveLength(0);
    expect(me.active.org_id).toBeNull();
  });

  it("clears active context on logout", async () => {
    authMock.signIn();
    await authMock.createOrg("Acme");
    await authMock.logout();
    await expect(authMock.me()).rejects.toMatchObject({ status: 401 });
  });
});

describe("auth mock — onboarding", () => {
  beforeEach(() => authMock.signIn());

  it("creates an org and makes the creator org_admin", async () => {
    const res = await authMock.createOrg("Mehta & Co");
    expect(res.org.name).toBe("Mehta & Co");
    expect(res.active.org_id).toBe(res.org.id);
    const me = await authMock.me();
    expect(me.orgs[0].role).toBe("org_admin");
  });

  it("adds a first company and sets it active", async () => {
    const { org } = await authMock.createOrg("Mehta & Co");
    const me = await authMock.createCompany(org.id, {
      name: "Sunrise",
      gstin: "27AAAPL1234C1ZV",
      pan: "AAAPL1234C",
      fy_start: "2026-04-01",
    });
    expect(me.orgs[0].companies).toHaveLength(1);
    expect(me.active.company_id).toBe(me.orgs[0].companies[0].id);
    // state_code derived from the GSTIN prefix
    expect(me.orgs[0].companies[0].state_code).toBe("27");
  });
});

describe("auth mock — switchers", () => {
  beforeEach(async () => {
    authMock.signIn();
    const a = await authMock.createOrg("Org A");
    await authMock.createCompany(a.org.id, {
      name: "A-Co",
      gstin: "27AAAPL1234C1ZV",
      pan: "AAAPL1234C",
      fy_start: "2026-04-01",
    });
    const b = await authMock.createOrg("Org B");
    await authMock.createCompany(b.org.id, {
      name: "B-Co",
      gstin: "29BBBPL1234C1ZV",
      pan: "BBBPL1234C",
      fy_start: "2026-04-01",
    });
  });

  it("switching org resets the active company to that org's first", async () => {
    const me = await authMock.me();
    const orgA = me.orgs.find((o) => o.name === "Org A")!;
    const res = await authMock.setActiveOrg(orgA.id);
    expect(res.active.org_id).toBe(orgA.id);
    expect(res.active.company_id).toBe(orgA.companies[0].id);
  });

  it("rejects switching to a company you don't belong to", async () => {
    await expect(authMock.setActiveCompany("c_nope")).rejects.toMatchObject({
      status: 403,
    });
  });
});

describe("auth mock — invite / accept / revoke", () => {
  let orgId: string;
  let companyId: string;

  beforeEach(async () => {
    authMock.reset();
    authMock.signIn();
    const res = await authMock.createOrg("Mehta & Co");
    orgId = res.org.id;
    const me = await authMock.createCompany(orgId, {
      name: "Sunrise",
      gstin: "27AAAPL1234C1ZV",
      pan: "AAAPL1234C",
      fy_start: "2026-04-01",
    });
    companyId = me.orgs[0].companies[0].id;
  });

  it("creates a pending invitation and an invited member", async () => {
    const inv = await authMock.invite(orgId, {
      email: "worker@firm.com",
      roles: [{ company_id: companyId, role: "accountant" }],
    });
    expect(inv.status).toBe("pending");
    const members = await authMock.listMembers(orgId);
    const invited = members.find((m) => m.user.email === "worker@firm.com");
    expect(invited?.status).toBe("invited");
    expect(invited?.role).toBe("accountant");
  });

  it("accepting a token activates invited members", async () => {
    await authMock.invite(orgId, {
      email: "worker@firm.com",
      roles: [{ company_id: companyId, role: "accountant" }],
    });
    const res = await authMock.acceptInvite("tok_abc");
    expect(res.activated).toBe(true);
    const members = await authMock.listMembers(orgId);
    expect(members.every((m) => m.status !== "invited")).toBe(true);
  });

  it("an empty token is a mismatch, not an activation", async () => {
    const res = await authMock.acceptInvite("");
    expect(res.activated).toBe(false);
    expect(res.reason).toBe("mismatch");
  });

  it("revoke soft-deactivates the membership", async () => {
    const members = await authMock.listMembers(orgId);
    const mine = members[0];
    const updated = await authMock.patchMember(orgId, mine.membership_id, {
      status: "revoked",
    });
    expect(updated.status).toBe("revoked");
  });

  it("reassigns role and company via patch", async () => {
    const members = await authMock.listMembers(orgId);
    const mine = members[0];
    const updated = await authMock.patchMember(orgId, mine.membership_id, {
      role: "auditor",
    });
    expect(updated.role).toBe("auditor");
  });
});
