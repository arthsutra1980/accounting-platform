import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { toast } from "sonner";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { DetailPanel } from "./detail-panel";
import * as api from "@/lib/api";
import type { DocumentRow } from "@/lib/api/auth-types";
import type { DocumentDetail } from "@/lib/api/types";
import { documentDetail, storedInvoice } from "@/test/fixtures/inbox";

vi.mock("@/lib/api", async (original) => ({
  ...(await original<typeof import("@/lib/api")>()),
  getDocument: vi.fn(),
  putExtraction: vi.fn(),
  recompute: vi.fn(),
}));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT =
  true;

let root: Root;
let host: HTMLDivElement;
let onDirty: ReturnType<typeof vi.fn>;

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
  onDirty = vi.fn();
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
