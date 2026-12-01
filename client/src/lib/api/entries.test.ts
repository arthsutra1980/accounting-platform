import { afterEach, describe, expect, it, vi } from "vitest";

import {
  ApiError,
  createEntry,
  createLedger,
  listAccountGroups,
  listLedgers,
  previewEntry,
} from "@/lib/api";
import type { EntryIntent } from "@/lib/api/types";
import {
  ACCOUNT_GROUPS,
  C1_CASH,
  C4_RESPONSE,
  ENTRY_DRAFT,
} from "@/test/fixtures/entry";

const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });

function mockFetch(status: number, body: unknown) {
  const fetch = vi.fn().mockResolvedValue(json(status, body));
  vi.stubGlobal("fetch", fetch);
  return fetch;
}

const INTENT: EntryIntent = {
  type: "sales",
  fy_id: "fy-1",
  date: "2026-04-30",
  party_ledger_id: "l-acme",
  taxable_value: "10000.00",
  gst_rate: "18",
  place_of_supply: "inter",
};

afterEach(() => vi.unstubAllGlobals());

describe("entry API (plan 0009 contract v1)", () => {
  it("previewEntry returns the C4 example unchanged, and sends the intent as-is", async () => {
    const fetch = mockFetch(200, C4_RESPONSE);
    const preview = await previewEntry(INTENT);
    expect(preview).toEqual(C4_RESPONSE.preview);
    const [url, init] = fetch.mock.calls[0];
    expect(url).toMatch(/\/api\/v1\/entries\/preview$/);
    expect(init.method).toBe("POST");
    expect(JSON.parse(init.body)).toEqual(INTENT);
  });

  it("previewEntry keeps a 422 detail for inline display", async () => {
    const detail =
      "place_of_supply: party has no state code; pick intra or inter";
    mockFetch(422, { detail });
    const err = await previewEntry(INTENT).catch((e) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect(err.status).toBe(422);
    expect(err.detail).toBe(detail);
  });

  it("createEntry unwraps the draft voucher", async () => {
    const fetch = mockFetch(201, { voucher: ENTRY_DRAFT });
    expect(await createEntry(INTENT)).toEqual(ENTRY_DRAFT);
    expect(fetch.mock.calls[0][0]).toMatch(/\/api\/v1\/entries$/);
  });

  it("ledgers carry the C1 additive fields; account groups unwrap C2", async () => {
    mockFetch(200, { ledgers: [C1_CASH] });
    expect(await listLedgers()).toEqual([C1_CASH]);
    mockFetch(200, { account_groups: ACCOUNT_GROUPS });
    expect(await listAccountGroups()).toEqual(ACCOUNT_GROUPS);
  });

  it("createLedger unwraps C3 and surfaces a 409 detail", async () => {
    const fetch = mockFetch(201, { ledger: C1_CASH });
    expect(await createLedger({ kind: "bank", name: "Cash" })).toEqual(C1_CASH);
    expect(JSON.parse(fetch.mock.calls[0][1].body)).toEqual({
      kind: "bank",
      name: "Cash",
    });
    mockFetch(409, { detail: "A ledger named Cash already exists" });
    const err = await createLedger({ kind: "bank", name: "cash" }).catch(
      (e) => e
    );
    expect(err.status).toBe(409);
    expect(err.message).toBe("A ledger named Cash already exists");
  });
});
