import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { EditOcrModal } from "./edit-ocr-modal";
import * as api from "@/lib/api";
import { documentDetail, storedInvoice } from "@/test/fixtures/inbox";

vi.mock("@/lib/api", async (original) => ({
  ...(await original<typeof import("@/lib/api")>()),
  recompute: vi.fn(),
  putExtraction: vi.fn(),
}));

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT =
  true;

const detail = documentDetail({ extraction: { invoices: [storedInvoice()] } });
let root: Root;
let host: HTMLDivElement;
let onSaved: ReturnType<typeof vi.fn>;

const input = (name: string) =>
  host.querySelector<HTMLInputElement>(`[name="${name}"]`)!;
const button = (label: string) =>
  [...host.querySelectorAll("button")].find((b) =>
    b.textContent?.includes(label)
  )!;

function type(name: string, value: string) {
  const el = input(name);
  Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!.call(
    el,
    value
  );
  act(() => {
    el.dispatchEvent(new Event("input", { bubbles: true }));
  });
}

async function click(label: string) {
  await act(async () => {
    button(label).click();
  });
}

beforeEach(() => {
  vi.mocked(api.recompute).mockReset();
  vi.mocked(api.putExtraction).mockReset();
  onSaved = vi.fn();
  host = document.createElement("div");
  document.body.appendChild(host);
  root = createRoot(host);
  act(() => {
    root.render(
      <EditOcrModal detail={detail} onClose={() => {}} onSaved={onSaved} />
    );
  });
});

afterEach(() => {
  act(() => root.unmount());
  host.remove();
});

describe("EditOcrModal", () => {
  it("shows every field of the mockup, filled from the reading", () => {
    const labels = [...host.querySelectorAll("form label")].map(
      (l) => l.childNodes[0].textContent
    );
    expect(labels).toEqual([
      "Type",
      "Invoice no",
      "Party",
      "GSTIN",
      "Date",
      "HSN / SAC",
      "Item",
      "Qty",
      "Rate (₹)",
      "Taxable (₹)",
      "CGST (₹)",
      "SGST (₹)",
      "IGST (₹)",
      "Total (₹)",
    ]);
    expect(host.querySelector("h3")!.textContent).toBe(
      "✎ Edit document — fix OCR before posting"
    );
    expect(input("party_name").value).toBe("Acme Traders");
    expect(input("quantity-0").value).toBe("10");
    expect(input("total").value).toBe("1180");
    expect(input("cgst").readOnly).toBe(true);
    expect(host.textContent).toContain("Correct whatever the OCR misread");
  });

  it("saves only the edited fields to the document", async () => {
    const saved = documentDetail({ status: "reviewed" });
    vi.mocked(api.putExtraction).mockResolvedValue(saved);
    type("party_name", "Acme Steel");
    type("party_gstin", "29abcde1234f1z9");
    expect(input("party_gstin").value).toBe("29ABCDE1234F1Z9");
    await click("Save corrections");
    expect(api.putExtraction).toHaveBeenCalledWith("d1", [
      { party_name: "Acme Steel", party_gstin: "29ABCDE1234F1Z9" },
    ]);
    expect(onSaved).toHaveBeenCalledWith(saved);
  });

  it("recomputes tax on the server from qty × rate", async () => {
    vi.mocked(api.recompute).mockResolvedValue([
      storedInvoice({
        taxable_total: 1250,
        tax: { cgst: 112.5, sgst: 112.5, igst: 0, cess: 0, round_off: 0 },
      }),
    ]);
    type("quantity-0", "12.5");
    await click("Recompute tax");
    const [sent] = vi.mocked(api.recompute).mock.calls[0][0];
    expect(sent.items[0]).toMatchObject({ quantity: 12.5, taxable_value: 1250 });
    expect(sent.items[0]).not.toHaveProperty("ledger");
    expect(input("taxable").value).toBe("1250");
    expect(input("cgst").value).toBe("112.5");
    expect(input("total").value).toBe("1475.00");
    expect(api.putExtraction).not.toHaveBeenCalled();
  });

  it("shows the server's refusal and keeps the modal open", async () => {
    vi.mocked(api.putExtraction).mockRejectedValue(
      new api.ApiError("a 'bridged' document cannot be reviewed", 409)
    );
    await click("Save corrections");
    expect(host.querySelector('[role="alert"]')!.textContent).toBe(
      "a 'bridged' document cannot be reviewed"
    );
    expect(onSaved).not.toHaveBeenCalled();
  });

  it("does not send an unreadable amount", async () => {
    type("total", "eleven");
    await click("Save corrections");
    expect(api.putExtraction).not.toHaveBeenCalled();
    expect(host.textContent).toContain("Enter the invoice total");
  });
});
