import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { listFinancialYears } from "./api";
import { bridgeWithReview, postWithReason } from "./bridge";
import { useBatch } from "./store/batch";
import { SAMPLE_INVOICES } from "./sample-data";
import { VOUCHER } from "@/test/fixtures/books";

type Reply = { status?: number; body: unknown };
let calls: { method: string; path: string; body: unknown }[] = [];

/** Fake the network: replies are keyed "METHOD /path". */
function serve(routes: Record<string, Reply>) {
  vi.stubGlobal("fetch", async (url: string, init?: RequestInit) => {
    const method = init?.method ?? "GET";
    const path = url.replace(/^https?:\/\/[^/]+/, "");
    calls.push({
      method,
      path,
      body: init?.body ? JSON.parse(init.body as string) : undefined,
    });
    const reply = routes[`${method} ${path}`] ?? { status: 404, body: {} };
    return new Response(JSON.stringify(reply.body), {
      status: reply.status ?? 200,
    });
  });
}

const invoice = SAMPLE_INVOICES[0];
const upload = {
  id: "doc-1",
  filename: "bills.pdf",
  status: "extracted",
  invoices: [invoice, { ...invoice, invoice_number: "SECOND" }],
  duplicate: false,
};
const BRIDGE = "POST /api/v1/documents/doc-1/bridge";

beforeEach(() => {
  calls = [];
  useBatch.getState().clear();
  vi.spyOn(console, "error").mockImplementation(() => {});
});
afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("upload results in the session batch", () => {
  it("keeps each invoice's document id and position", () => {
    useBatch.getState().addDocuments([upload]);
    expect(
      useBatch.getState().items.map((i) => [i.documentId, i.docIndex])
    ).toEqual([
      ["doc-1", 0],
      ["doc-1", 1],
    ]);
  });

  it("a re-upload doesn't duplicate or overwrite the session copy", () => {
    useBatch.getState().addDocuments([upload]);
    const [first] = useBatch.getState().items;
    useBatch
      .getState()
      .updateInvoice(first.id, { ...invoice, party_name: "Edited" });
    useBatch.getState().addDocuments([{ ...upload, duplicate: true }]);
    expect(useBatch.getState().items).toHaveLength(2);
    expect(useBatch.getState().items[0].invoice.party_name).toBe("Edited");
  });
});

describe("bridgeWithReview", () => {
  it("bridges straight away when nothing was edited", async () => {
    useBatch.getState().addDocuments([upload]);
    serve({ [BRIDGE]: { body: { items: [] } } });
    await bridgeWithReview("doc-1");
    expect(calls.map((c) => c.method)).toEqual(["POST"]);
  });

  it("saves the reviewed edit, in stored order, before bridging", async () => {
    useBatch.getState().addDocuments([upload]);
    const second = useBatch.getState().items[1];
    useBatch
      .getState()
      .updateInvoice(second.id, { ...second.invoice, party_name: "Fixed Co" });
    // a recompute clears `dirty` but the edit must still be saved
    useBatch
      .getState()
      .updateInvoice(second.id, useBatch.getState().items[1].invoice, false);
    serve({
      "GET /api/v1/documents/doc-1": {
        body: { extraction: { invoices: upload.invoices } },
      },
      "PUT /api/v1/documents/doc-1/extraction": { body: {} },
      [BRIDGE]: { body: { items: [] } },
    });

    await bridgeWithReview("doc-1");

    expect(calls.map((c) => c.method)).toEqual(["GET", "PUT", "POST"]);
    const sent = (calls[1].body as { invoices: Record<string, unknown>[] })
      .invoices;
    expect(sent[0]).toEqual({});
    expect(sent[1].party_name).toBe("Fixed Co");
    expect(sent[1]).not.toHaveProperty("journal");

    // saved once: bridging again must not resend this session's copy
    calls = [];
    await bridgeWithReview("doc-1");
    expect(calls.map((c) => c.method)).toEqual(["POST"]);
  });

  it("never books the unreviewed reading if saving the review fails", async () => {
    useBatch.getState().addDocuments([upload]);
    const [first] = useBatch.getState().items;
    useBatch.getState().updateInvoice(first.id, first.invoice);
    serve({
      "GET /api/v1/documents/doc-1": {
        body: { extraction: { invoices: upload.invoices } },
      },
      "PUT /api/v1/documents/doc-1/extraction": {
        status: 422,
        body: { detail: "Wrong invoice count" },
      },
    });
    await expect(bridgeWithReview("doc-1")).resolves.toMatchObject({
      kind: "refused",
      message: "Wrong invoice count",
    });
    expect(calls.some((c) => c.path.endsWith("/bridge"))).toBe(false);
    expect(useBatch.getState().items[0].edited).toBe(true);
  });

  it("reports a refused document with the engine's reason", async () => {
    serve({
      [BRIDGE]: {
        status: 422,
        body: { detail: "a 'gstr2a' document is never bridged into vouchers" },
      },
    });
    await expect(bridgeWithReview("doc-1")).resolves.toEqual({
      kind: "refused",
      message: "a 'gstr2a' document is never bridged into vouchers",
      items: [],
    });
  });

  it("keeps the per-invoice reasons when nothing can be bridged", async () => {
    const item = { invoice_index: 0, status: "error" };
    serve({
      [BRIDGE]: {
        status: 422,
        body: { detail: { message: "no invoice", items: [item] } },
      },
    });
    await expect(bridgeWithReview("doc-1")).resolves.toEqual({
      kind: "refused",
      message: "no invoice",
      items: [item],
    });
  });

  it("throws on other failures", async () => {
    serve({ [BRIDGE]: { status: 500, body: {} } });
    await expect(bridgeWithReview("doc-1")).rejects.toMatchObject({
      status: 500,
    });
  });
});

describe("postWithReason", () => {
  const route = "POST /api/v1/vouchers/v-1/post";

  it("unwraps the posted voucher", async () => {
    serve({ [route]: { body: { voucher: VOUCHER } } });
    await expect(postWithReason("v-1")).resolves.toEqual(VOUCHER);
  });

  it.each([409, 422])("explains a %i refusal", async (status) => {
    serve({ [route]: { status, body: { detail: "period is locked" } } });
    await expect(postWithReason("v-1")).rejects.toThrow(
      "Couldn't post this voucher: period is locked"
    );
  });
});

describe("posting a draft refused by the cash rule (K10)", () => {
  it("says why, with the server's message", async () => {
    const message =
      "Cash would go ₹1,000.00 below zero on 1-Dec-2026. Record the cash coming in first.";
    serve({
      "POST /api/v1/vouchers/v-1/post": { status: 409, body: { detail: message } },
    });
    await expect(postWithReason("v-1")).rejects.toThrow(
      `Couldn't post this voucher: ${message}`
    );
  });
});

describe("listFinancialYears", () => {
  it("reads the K4 list route", async () => {
    const years = [{ id: "fy-1", label: "FY 2026-27" }];
    serve({
      "GET /api/v1/financial-years": { body: { financial_years: years } },
    });
    await expect(listFinancialYears()).resolves.toEqual(years);
    expect(calls).toHaveLength(1);
  });

  it("does not hide a real failure", async () => {
    serve({ "GET /api/v1/financial-years": { status: 500, body: {} } });
    await expect(listFinancialYears()).rejects.toMatchObject({ status: 500 });
  });
});
