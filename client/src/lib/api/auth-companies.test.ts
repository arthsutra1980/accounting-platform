import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { createCompany, getMe } from "./auth";
import { authMock } from "./auth-mock";

const INPUT = { name: "Sunrise", gstin: "", pan: "", fy_start: "2026-04-01" };

const respond = (status: number, body: unknown) =>
  vi.fn().mockResolvedValue(new Response(JSON.stringify(body), { status }));

afterEach(() => vi.unstubAllGlobals());

describe("mapMe (AC3)", () => {
  it("carries each company's registration type and filing frequency", async () => {
    vi.stubGlobal(
      "fetch",
      respond(200, {
        user: { id: "u", email: "a@b.in", name: "A", status: "active" },
        memberships: [
          {
            id: "m",
            org_id: "o",
            company_id: "c1",
            role: "business_owner",
            status: "active",
          },
        ],
        orgs: [{ id: "o", name: "O" }],
        companies: [
          {
            id: "c1",
            name: "Sunrise",
            gstin: "",
            state_code: "21",
            registration_type: "Unregistered",
            gst_filing_frequency: "quarterly",
          },
        ],
        active_org_id: "o",
        active_company_id: "c1",
      })
    );
    const me = await getMe();
    expect(me.orgs[0].role).toBeNull();
    expect(me.orgs[0].companies[0]).toMatchObject({
      registration_type: "Unregistered",
      gst_filing_frequency: "quarterly",
      role: "business_owner",
    });
  });
});

describe("createCompany (AC1)", () => {
  it("posts the body and returns the first year", async () => {
    const year = { id: "fy", label: "FY 2026-27" };
    const fetch = respond(201, { financial_year: year });
    vi.stubGlobal("fetch", fetch);
    await expect(
      createCompany("o", { ...INPUT, state_code: "29" })
    ).resolves.toEqual({ financial_year: year });
    expect(fetch).toHaveBeenCalledTimes(1);
    expect(JSON.parse(fetch.mock.calls[0][1].body)).toMatchObject({
      name: "Sunrise",
      state_code: "29",
    });
  });

  it("keeps the server's 422 detail on the error", async () => {
    vi.stubGlobal("fetch", respond(422, { detail: "Choose a state." }));
    await expect(createCompany("o", INPUT)).rejects.toMatchObject({
      status: 422,
      detail: "Choose a state.",
    });
  });
});

describe("auth mock — companies (AC1 + AC3)", () => {
  let orgId: string;
  beforeEach(async () => {
    authMock.reset();
    authMock.signIn();
    orgId = (await authMock.createOrg("Mehta & Co")).org.id;
    await authMock.createCompany(orgId, {
      ...INPUT,
      gstin: "27AAPFU0939F1ZV",
    });
  });

  it("applies the defaults and lists by name", async () => {
    const me = await authMock.createCompany(orgId, {
      ...INPUT,
      name: "Kiran Stores",
      state_code: "29",
    });
    const [kiran, sunrise] = me.orgs[0].companies;
    expect(kiran).toMatchObject({
      state_code: "29",
      registration_type: "Unregistered",
      gst_filing_frequency: "monthly",
    });
    expect(me.active.company_id).toBe(kiran.id);
    expect(sunrise).toMatchObject({
      state_code: "27",
      registration_type: "Regular",
    });
  });

  it("409s on a duplicate name or GSTIN", async () => {
    await expect(
      authMock.createCompany(orgId, { ...INPUT, name: " SUNRISE " })
    ).rejects.toMatchObject({
      status: 409,
      detail:
        'A company named "SUNRISE" already exists in this organization.',
    });
    await expect(
      authMock.createCompany(orgId, {
        ...INPUT,
        name: "X",
        gstin: "27AAPFU0939F1ZV",
      })
    ).rejects.toMatchObject({
      status: 409,
      detail:
        "A company with GSTIN 27AAPFU0939F1ZV already exists in this organization.",
    });
  });

  it("without an org-wide role: 403, and only granted companies are listed", async () => {
    const co = (id: string, role: string | null) => ({ id, name: id, role });
    const stored = JSON.stringify({
        signedIn: true,
        user: { id: "u", email: "k@x.in", name: "K", status: "active" },
        active: { org_id: "o", company_id: "C1" },
        orgs: [
          {
            id: "o",
            name: "O",
            role: null,
            companies: [co("C2", null), co("C1", "accountant")],
          },
        ],
        members: [],
        invitations: [],
        documents: [],
    });
    vi.stubGlobal("window", {
      localStorage: { getItem: () => stored, setItem: () => {} },
    });
    vi.resetModules(); // a fresh mock reads the stored state
    const fresh = (await import("./auth-mock")).authMock;
    const me = await fresh.me();
    expect(me.orgs[0].companies.map((c) => c.id)).toEqual(["C1"]);
    await expect(
      fresh.createCompany("o", { ...INPUT, name: "Y" })
    ).rejects.toMatchObject({ status: 403 });
  });
});
