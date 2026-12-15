import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { toast } from "sonner";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { DetailPanel } from "./detail-panel";
import * as api from "@/lib/api";
import { getOriginalUrl } from "@/lib/api/retention";
import type { DocumentRow } from "@/lib/api/auth-types";
import type { DocumentDetail } from "@/lib/api/types";
import {
  documentDetail,
  documentInvoice,
  storedInvoice,
} from "@/test/fixtures/inbox";
import { utkalExceptions } from "@/test/fixtures/review";

vi.mock("@/lib/api", async (original) => ({
  ...(await original<typeof import("@/lib/api")>()),
  getDocument: vi.fn(),
  putExtraction: vi.fn(),
  recompute: vi.fn(),
  bridgeDocument: vi.fn(),
  postVoucher: vi.fn(),
  discardDocument: vi.fn(),
  requeueDocument: vi.fn(),
}));
vi.mock("@/lib/api/retention", () => ({
  getOriginalUrl: vi.fn().mockResolvedValue({
    kind: "no_original",
    message: "No original was kept for this document.",
  }),
}));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
vi.mock("@/lib/auth/auth-context", () => ({
  useAuth: () => ({
    activeCompany: { id: "c1", name: "Co", role: "org_admin" },
    activeOrg: null,
  }),
}));

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT =
  true;

let root: Root;
let host: HTMLDivElement;
let onDirty: ReturnType<typeof vi.fn>;
let onPin: ReturnType<typeof vi.fn>;
let onDiscarded: ReturnType<typeof vi.fn>;

const button = (label: string) =>
  [...host.querySelectorAll("button")].find((b) =>
    b.textContent?.includes(label)
  );
const flush = async () => {
  for (let i = 0; i < 10; i++)
    await act(async () => {
      await new Promise((r) => setTimeout(r, 0));
    });
};

async function mount(detail: DocumentDetail) {
  vi.mocked(api.getDocument).mockResolvedValue(detail);
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  act(() => {
    root.render(
      <QueryClientProvider client={qc}>
        <DetailPanel
          companyId="c1"
          doc={detail as unknown as DocumentRow}
          onDirtyChange={onDirty}
          onPin={onPin}
          onDiscarded={onDiscarded}
        />
      </QueryClientProvider>
    );
  });
  await flush();
}

beforeEach(() => {
  vi.mocked(api.getDocument).mockReset();
  vi.mocked(api.putExtraction).mockReset();
  vi.mocked(toast.success).mockReset();
  vi.mocked(api.bridgeDocument).mockReset();
  vi.mocked(api.postVoucher).mockReset();
  vi.mocked(api.discardDocument).mockReset();
  vi.mocked(api.requeueDocument).mockReset();
  onDirty = vi.fn();
  onPin = vi.fn();
  onDiscarded = vi.fn();
  host = document.createElement("div");
  document.body.appendChild(host);
  root = createRoot(host);
});

afterEach(() => {
  act(() => root.unmount());
  host.remove();
});

describe("DetailPanel editing in place", () => {
  it("swaps the panel for the editor and back", async () => {
    await mount(documentDetail({ extraction: { invoices: [storedInvoice()] } }));
    expect(host.querySelectorAll("[data-stage]")).toHaveLength(9);
    await act(async () => button("✎ Edit OCR")!.click());
    expect(host.querySelector('[name="party_name"]')).not.toBeNull();
    expect(host.querySelectorAll("[data-stage]")).toHaveLength(0); // stepper gone
    expect(button("✎ Edit OCR")).toBeUndefined();
    await act(async () => button("Back to document")!.click());
    expect(host.querySelector('[name="party_name"]')).toBeNull();
    expect(host.querySelectorAll("[data-stage]")).toHaveLength(9);
    expect(onDirty).toHaveBeenLastCalledWith(false);
  });

  it("re-checks a rejected duplicate and returns to the moved document", async () => {
    const rejected = documentDetail({
      status: "rejected_duplicate",
      extraction: { invoices: [storedInvoice()] },
    });
    const reviewed = { ...rejected, status: "reviewed" as const, duplicate: null };
    await mount(rejected);
    await act(async () => button("Fix & re-check")!.click());
    vi.mocked(api.putExtraction).mockResolvedValue(reviewed);
    vi.mocked(api.getDocument).mockResolvedValue(reviewed);
    await act(async () => button("Save & re-check")!.click());
    await flush();
    expect(toast.success).toHaveBeenCalledWith("Re-checked — moved to Review");
    expect(host.querySelector('[name="party_name"]')).toBeNull();
    expect(host.querySelectorAll("[data-stage]")).toHaveLength(9);
  });
});

describe("DetailPanel company guard (plan 0015 A9)", () => {
  const guarded = (
    direction: "unknown" | "purchase",
    severity: "error" | "warning"
  ) =>
    documentDetail({
      status: direction === "unknown" ? "extracted" : "reviewed",
      extraction: {
        invoices: [
          storedInvoice({
            direction,
            exceptions: [
              { code: "COMPANY_NOT_ON_INVOICE", severity, message: "Not ours." },
            ],
          }),
        ],
      },
    });

  it("lets the reviewer choose Purchase, which unblocks Approve & post", async () => {
    await mount(guarded("unknown", "error"));
    expect(button("Approve")!.disabled).toBe(true);
    await act(async () => button("✎ Edit OCR")!.click());
    const select = host.querySelector<HTMLSelectElement>('[name="direction"]')!;
    expect(select.value).toBe("unknown");
    expect(select.selectedOptions[0].textContent).toBe(
      "Not set — choose Sale or Purchase"
    );
    act(() => {
      select.value = "purchase";
      select.dispatchEvent(new Event("change", { bubbles: true }));
    });
    const saved = guarded("purchase", "warning");
    vi.mocked(api.putExtraction).mockResolvedValue(saved);
    vi.mocked(api.getDocument).mockResolvedValue(saved);
    await act(async () => button("Save corrections")!.click());
    await flush();
    expect(vi.mocked(api.putExtraction).mock.calls[0][1]).toEqual([
      { direction: "purchase" },
    ]);
    expect(
      host
        .querySelector('[data-exception="COMPANY_NOT_ON_INVOICE"]')!
        .getAttribute("data-severity")
    ).toBe("warning");
    expect(button("Approve")!.disabled).toBe(false);
  });
});

describe("DetailPanel checklist actions (plan 0019)", () => {
  const flagged = () =>
    documentDetail({
      extraction: {
        invoices: [
          storedInvoice({
            direction: "unknown",
            items: [],
            exceptions: utkalExceptions,
          }),
        ],
      },
    });

  it.each([
    ["Set place of supply", "place_of_supply_code"],
    ["It's mine, set sale or purchase", "direction"],
    ["Add line items", "item-0"],
    ["Add pincode", "party_pincode"],
  ])("%s opens the editor at that field", async (label, name) => {
    await mount(flagged());
    await act(async () => button(label)!.click());
    expect(document.activeElement?.getAttribute("name")).toBe(name);
  });

  it("opens on the flagged invoice of a multi-invoice file", async () => {
    await mount(
      documentDetail({
        extraction: {
          invoices: [
            storedInvoice(),
            storedInvoice({
              invoice_number: "B-2",
              exceptions: [
                {
                  code: "MISSING_INVOICE_DATE",
                  severity: "error",
                  message: "Invoice / Voucher Date is missing.",
                },
              ],
            }),
          ],
        },
        invoices: [
          documentInvoice(),
          documentInvoice({ invoice_index: 1, invoice_number: "B-2" }),
        ],
      })
    );
    await act(async () => button("Set date")!.click());
    expect(document.activeElement?.getAttribute("name")).toBe("invoice_date");
    expect(
      host.querySelector<HTMLInputElement>('[name="invoice_number"]')!.value
    ).toBe("B-2");
  });

  it("Discard in the list asks for the same confirmation as the header", async () => {
    await mount(flagged());
    const inList = [
      ...host.querySelectorAll<HTMLButtonElement>("[data-exception] button"),
    ].find((b) => b.textContent === "Discard")!;
    await act(async () => inList.click());
    expect(host.querySelector('[role="alertdialog"]')).not.toBeNull();
    expect(api.discardDocument).not.toHaveBeenCalled();
  });
});

const draftVoucher = (id: string, key: number) => ({
  id,
  status: "draft",
  number: null,
  source_item_key: key,
  voucher_type_id: "t",
  reversal_voucher_id: null,
});

describe("DetailPanel actions", () => {
  it("discards only after the confirmation, then clears the selection", async () => {
    vi.mocked(api.discardDocument).mockResolvedValue(undefined);
    await mount(documentDetail());
    await act(async () => button("Discard")!.click());
    expect(api.discardDocument).not.toHaveBeenCalled();
    expect(host.querySelector('[role="alertdialog"]')).not.toBeNull();
    await act(async () => button("Keep it")!.click());
    expect(host.querySelector('[role="alertdialog"]')).toBeNull();
    await act(async () => button("Discard")!.click());
    await act(async () => button("Discard document")!.click());
    await flush();
    expect(api.discardDocument).toHaveBeenCalledTimes(1);
    expect(vi.mocked(api.discardDocument).mock.calls[0][0]).toBe("d1");
    expect(onDiscarded).toHaveBeenCalled();
    expect(toast.success).toHaveBeenCalledWith("Document discarded");
  });

  it("shows why a discard was refused", async () => {
    vi.mocked(api.discardDocument).mockRejectedValue(
      new api.ApiError("x", 409, "a 'bridged' document cannot be discarded")
    );
    await mount(documentDetail());
    await act(async () => button("Discard")!.click());
    await act(async () => button("Discard document")!.click());
    await flush();
    expect(host.querySelector('[role="alert"]')!.textContent).toContain(
      "It is “Bridged” now"
    );
    expect(onDiscarded).not.toHaveBeenCalled();
  });

  it("re-queues a failed document and keeps it selected", async () => {
    vi.mocked(api.requeueDocument).mockResolvedValue({
      id: "d1",
      filename: "a-1.pdf",
      status: "queued",
      invoices: [],
      duplicate: false,
    });
    await mount(documentDetail({ status: "failed", invoices: [] }));
    await act(async () => button("↻ Re-queue")!.click());
    await flush();
    expect(api.requeueDocument).toHaveBeenCalledTimes(1);
    expect(onPin).toHaveBeenCalled();
    expect(toast.success).toHaveBeenCalledWith("Queued to be read again");
  });

  it("re-queues a stuck document once, then explains a still_processing 409", async () => {
    let reject!: (e: unknown) => void;
    vi.mocked(api.requeueDocument).mockReturnValue(
      new Promise((_, r) => {
        reject = r;
      })
    );
    await mount(documentDetail({ status: "processing", invoices: [], stale: true }));
    await act(async () => button("↻ Re-queue")!.click());
    // disabled while in flight: a second click sends nothing
    expect(button("↻ Re-queue")!.disabled).toBe(true);
    await act(async () => button("↻ Re-queue")!.click());
    expect(api.requeueDocument).toHaveBeenCalledTimes(1);
    await act(async () =>
      reject(
        new api.ApiError("x", 409, {
          code: "still_processing",
          message: "This document is still being read.",
          retry_after_seconds: 61,
        })
      )
    );
    await flush();
    expect(host.querySelector('[role="alert"]')!.textContent).toContain(
      "Try again in 2 min"
    );
  });

  it("approves in two steps: drafts for every invoice, then each is posted", async () => {
    const twoInvoices = documentDetail({
      extraction: { invoices: [storedInvoice(), storedInvoice()] },
    });
    let finishBridge: (v: unknown) => void = () => {};
    vi.mocked(api.bridgeDocument).mockReturnValue(
      new Promise((r) => (finishBridge = r)) as never
    );
    await mount(twoInvoices);
    await act(async () => button("Approve & post")!.click());
    // in flight: every action waits, and a second click sends nothing
    expect(button("Approve & post")!.disabled).toBe(true);
    expect(button("Discard")!.disabled).toBe(true);
    expect(button("Edit OCR")!.disabled).toBe(true);
    await act(async () => button("Approve & post")!.click());
    expect(api.bridgeDocument).toHaveBeenCalledTimes(1);
    expect(onPin).toHaveBeenCalled();
    expect(host.textContent).toContain("Creating draft vouchers");
    // nothing is posted by the approval itself (P4)
    expect(api.postVoucher).not.toHaveBeenCalled();

    const bridged = {
      ...twoInvoices,
      status: "bridged" as const,
      vouchers: [draftVoucher("va", 0), draftVoucher("vb", 1)],
    };
    vi.mocked(api.getDocument).mockResolvedValue(bridged);
    await act(async () =>
      finishBridge([
        { invoice_index: 0, status: "created", voucher_id: "va", voucher_status: "draft", error_code: null, message: null },
        { invoice_index: 1, status: "created", voucher_id: "vb", voucher_status: "draft", error_code: null, message: null },
      ])
    );
    await flush();
    expect(host.querySelectorAll("[data-draft]")).toHaveLength(2);
    expect(host.textContent).toContain("This file holds 2 invoices");
    const postButtons = [...host.querySelectorAll("button")].filter((b) =>
      b.textContent?.includes("Post voucher")
    );
    expect(postButtons).toHaveLength(2);

    vi.mocked(api.postVoucher).mockResolvedValue({ id: "va", status: "posted", number: "PUR-0001" } as never);
    await act(async () => postButtons[0].click());
    expect(api.postVoucher).not.toHaveBeenCalled(); // asks first
    await act(async () => button("Confirm post")!.click());
    await flush();
    expect(api.postVoucher).toHaveBeenCalledTimes(1);
    expect(vi.mocked(api.postVoucher).mock.calls[0][0]).toBe("va");
  });

  it("shows a friendly reason when the engine refuses", async () => {
    vi.mocked(api.bridgeDocument).mockRejectedValue(
      new api.ApiError("x", 422, "GSTR-2A rows are reconciliation input and are never bridged")
    );
    await mount(documentDetail());
    await act(async () => button("Approve & post")!.click());
    await flush();
    expect(host.querySelector('[role="alert"]')!.textContent).toContain(
      "matched against your purchases and never posted"
    );
  });

  it("explains a stale status refusal (409)", async () => {
    vi.mocked(api.bridgeDocument).mockRejectedValue(
      new api.ApiError("x", 409, "a 'queued' document cannot be bridged")
    );
    await mount(documentDetail());
    await act(async () => button("Approve & post")!.click());
    await flush();
    expect(host.querySelector('[role="alert"]')!.textContent).toContain(
      "hasn't been read and reviewed yet"
    );
  });
});

describe("DetailPanel — View original (plan 0021 FE4)", () => {
  const withOriginal = (state: "stored" | "none" | "deleted") =>
    documentDetail({
      extraction: { invoices: [storedInvoice()] },
      original: {
        state,
        content_type: state === "none" ? null : "application/pdf",
        byte_size: null,
        retention_class: null,
        retain_until: null,
        deleted_at: null,
      },
    });
  const modal = () => host.querySelector('[role="dialog"]');

  it("is hidden when there is no original, and when the payload lacks the field", async () => {
    await mount(withOriginal("none"));
    expect(button("View original")).toBeUndefined();
    await mount(documentDetail({ extraction: { invoices: [storedInvoice()] } }));
    expect(button("View original")).toBeUndefined();
  });

  it("opens the viewer for this document, closes on Escape, Close and backdrop", async () => {
    await mount(withOriginal("stored"));
    expect(modal()).toBeNull();
    await act(async () => button("View original")!.click());
    expect(modal()).not.toBeNull();
    expect(modal()!.getAttribute("aria-label")).toContain("a-1.pdf");
    expect(vi.mocked(getOriginalUrl)).toHaveBeenCalledWith("d1");
    // the modal is a sibling of the document panel, not inside another dialog
    expect(modal()!.parentElement!.closest('[role="dialog"]')).toBeNull();
    await act(async () => {
      document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape" }));
    });
    expect(modal()).toBeNull();
    await act(async () => button("View original")!.click());
    await act(async () =>
      host.querySelector<HTMLElement>('[aria-label="Close"]')!.click()
    );
    expect(modal()).toBeNull();
    await act(async () => button("View original")!.click());
    await act(async () => {
      modal()!.dispatchEvent(new MouseEvent("mousedown", { bubbles: true }));
    });
    expect(modal()).toBeNull();
  });

  it("is offered for a deleted original too (the viewer explains)", async () => {
    await mount(withOriginal("deleted"));
    expect(button("View original")).toBeDefined();
  });
});
