import { afterEach, describe, expect, it, vi } from "vitest";

import {
  ApiError,
  createMasterLedger,
  createParty,
  deleteMasterLedger,
  deleteParty,
  getChartOfAccounts,
  getLedgerStatement,
  listParties,
  updateMasterLedger,
  updateParty,
} from "@/lib/api";
import { M1_CHART, M2_PARTIES, M7_STATEMENT } from "@/test/fixtures/masters";

const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });

function mockFetch(status: number, body?: unknown) {
  const fetch = vi
    .fn()
    .mockImplementation(async () =>
      body === undefined ? new Response(null, { status }) : json(status, body)
    );
  vi.stubGlobal("fetch", fetch);
  return fetch;
}

afterEach(() => vi.unstubAllGlobals());

describe("Masters API (plan 0011 contract v1)", () => {
  it("M1 unwraps `chart`; fy_id only when given", async () => {
    const fetch = mockFetch(200, M1_CHART);
    expect(await getChartOfAccounts()).toEqual(M1_CHART.chart);
    expect(fetch.mock.calls[0][0]).toMatch(/\/api\/v1\/chart-of-accounts$/);
    await getChartOfAccounts("fy-1");
    expect(fetch.mock.calls[1][0]).toMatch(/chart-of-accounts\?fy_id=fy-1$/);
  });

  it("M2 unwraps `parties`", async () => {
    const fetch = mockFetch(200, M2_PARTIES);
    expect(await listParties("fy-1")).toEqual(M2_PARTIES.parties);
    expect(fetch.mock.calls[0][0]).toMatch(/\/api\/v1\/parties\?fy_id=fy-1$/);
  });

  it("M3/M4/M8 hit /masters/ledgers with the right verbs and bodies", async () => {
    const fetch = mockFetch(201, { ledger: { id: "l-1" } });
    await createMasterLedger({ name: "Furniture", account_group_id: "g-fixed" });
    let [url, init] = fetch.mock.calls[0];
    expect(url).toMatch(/\/api\/v1\/masters\/ledgers$/);
    expect(init.method).toBe("POST");
    expect(JSON.parse(init.body)).toEqual({
      name: "Furniture",
      account_group_id: "g-fixed",
    });

    await updateMasterLedger("l-1", { name: "Furniture & Fixtures" });
    [url, init] = fetch.mock.calls[1];
    expect(url).toMatch(/\/api\/v1\/masters\/ledgers\/l-1$/);
    expect(init.method).toBe("PATCH");
    expect(JSON.parse(init.body)).toEqual({ name: "Furniture & Fixtures" });

    mockFetch(204);
    await expect(deleteMasterLedger("l-1")).resolves.toBeUndefined();
  });

  it("M5/M6/M9 hit /parties", async () => {
    const fetch = mockFetch(201, { party: M2_PARTIES.parties.customers[0] });
    const party = await createParty({
      party_type: "customer",
      name: "Acme Traders",
      state_code: "29",
    });
    expect(party.name).toBe("Acme Traders");
    expect(fetch.mock.calls[0][1].method).toBe("POST");

    await updateParty("p-acme", { gstin: "" });
    const [url, init] = fetch.mock.calls[1];
    expect(url).toMatch(/\/api\/v1\/parties\/p-acme$/);
    expect(init.method).toBe("PATCH");
    expect(JSON.parse(init.body)).toEqual({ gstin: "" });

    const del = mockFetch(204);
    await deleteParty("p-acme");
    expect(del.mock.calls[0][1].method).toBe("DELETE");
  });

  it("M7 sends only the filters it has", async () => {
    const fetch = mockFetch(200, M7_STATEMENT);
    expect(await getLedgerStatement("l-hdfc")).toEqual(M7_STATEMENT.statement);
    expect(fetch.mock.calls[0][0]).toMatch(/\/ledgers\/l-hdfc\/statement$/);
    await getLedgerStatement("l-hdfc", {
      fyId: "fy-1",
      from: "2026-10-01",
      to: null,
    });
    expect(fetch.mock.calls[1][0]).toMatch(
      /statement\?fy_id=fy-1&from=2026-10-01$/
    );
  });

  it("keeps a 409 detail as the error message (curated domain text)", async () => {
    mockFetch(409, { detail: "a ledger named 'Cash' already exists" });
    const err = await createMasterLedger({
      name: "cash",
      account_group_id: "g",
    }).catch((e) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect(err.status).toBe(409);
    expect(err.message).toBe("a ledger named 'Cash' already exists");
  });
});
