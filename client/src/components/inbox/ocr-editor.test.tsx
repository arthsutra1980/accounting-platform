import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { OcrEditor, PREVIEW_DELAY_MS, TAX_LOCK_HINT } from "./ocr-editor";
import * as api from "@/lib/api";
import type { DocumentDetail } from "@/lib/api/types";
import { documentDetail, storedInvoice } from "@/test/fixtures/inbox";

vi.mock("@/lib/api", async (original) => ({
  ...(await original<typeof import("@/lib/api")>()),
  recompute: vi.fn(),
  putExtraction: vi.fn(),
}));

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT =
  true;

const extracted = documentDetail({
  extraction: { invoices: [storedInvoice()] },
});
const rejected = documentDetail({
  status: "rejected_duplicate",
  extraction: { invoices: [storedInvoice()] },
});

let root: Root;
let host: HTMLDivElement;
let onSaved: ReturnType<typeof vi.fn>;
let onBack: ReturnType<typeof vi.fn>;
let onDirty: ReturnType<typeof vi.fn>;
let onOpen: ReturnType<typeof vi.fn>;

const input = (name: string) =>
  host.querySelector<HTMLInputElement>(`[name="${name}"]`)!;
const button = (label: string) =>
  [...host.querySelectorAll("button")].find((b) =>
    b.textContent?.includes(label)
  )!;
const alerts = () =>
  [...host.querySelectorAll('[role="alert"]')].map((a) => a.textContent);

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

function mount(detail: DocumentDetail) {
  act(() => {
    root.render(
      <OcrEditor
        detail={detail}
        onBack={onBack}
        onSaved={onSaved}
        onDirtyChange={onDirty}
        onOpenDocument={onOpen}
      />
    );
  });
}

beforeEach(() => {
  vi.mocked(api.recompute).mockReset();
  vi.mocked(api.putExtraction).mockReset();
  onSaved = vi.fn();
  onBack = vi.fn();
  onDirty = vi.fn();
  onOpen = vi.fn();
  host = document.createElement("div");
  document.body.appendChild(host);
  root = createRoot(host);
});

afterEach(() => {
  act(() => root.unmount());
  host.remove();
  vi.restoreAllMocks();
  vi.useRealTimers();
});

describe("OcrEditor", () => {
  const select = (name: string, value: string) => {
    const el = host.querySelector<HTMLSelectElement>(`select[name="${name}"]`)!;
    act(() => {
      el.value = value;
      el.dispatchEvent(new Event("change", { bubbles: true }));
    });
  };
  const sent = () => vi.mocked(api.putExtraction).mock.calls[0][1];

  it("sends a changed place of supply by its code only", async () => {
    vi.mocked(api.putExtraction).mockResolvedValue(extracted);
    mount(extracted);
    select("place_of_supply_code", "21");
    await click("Save corrections");
    expect(sent()).toEqual([{ place_of_supply_code: "21" }]);
  });

  it("sends a party state with its name, and a pincode as typed", async () => {
    vi.mocked(api.putExtraction).mockResolvedValue(extracted);
    mount(extracted);
    select("party_state_code", "21");
    type("party_pincode", "751010");
    await click("Save corrections");
    expect(sent()).toEqual([
      { party_state_code: "21", party_state: "Odisha", party_pincode: "751010" },
    ]);
  });

  it("flags a short pincode and saves nothing", async () => {
    mount(extracted);
    type("party_pincode", "7510");
    await click("Save corrections");
    expect(host.textContent).toContain("A pincode has 6 digits");
    expect(api.putExtraction).not.toHaveBeenCalled();
  });

  it("shows a misread state code as itself", () => {
    mount(
      documentDetail({
        extraction: {
          invoices: [storedInvoice({ place_of_supply_code: "55" })],
        },
      })
    );
    const el = host.querySelector<HTMLSelectElement>(
      '[name="place_of_supply_code"]'
    )!;
    expect(el.value).toBe("55");
  });

  it("shows every field, filled from the reading, with a way back", () => {
    mount(extracted);
    const labels = [...host.querySelectorAll("form label")].map(
      (l) => l.childNodes[0].textContent
    );
    expect(labels).toEqual([
      "Type",
      "Invoice no",
      "Party",
      "GSTIN",
      "Party state",
      "Party pincode",
      "Place of supply",
      "Date",
      "HSN / SAC",
      "Item",
      "Qty",
      "Rate (₹)",
      "GST %",
      "Taxable (₹)",
      "CGST (₹)",
      "SGST (₹)",
      "IGST (₹)",
      "Total (₹)",
    ]);
    expect(host.querySelector("h3")!.textContent).toBe(
      "✎ Edit document — fix OCR before posting"
    );
    expect(button("Back to document")).toBeTruthy();
    expect(host.querySelector('[role="dialog"]')).toBeNull(); // no modal
    expect(input("party_name").value).toBe("Acme Traders");
    expect(input("gst-0").value).toBe("18");
    expect(input("total").value).toBe("1180");
  });

  it("locks CGST, SGST and IGST with an icon and an accessible hint", () => {
    mount(extracted);
    for (const name of ["cgst", "sgst", "igst"]) {
      const el = input(name);
      expect(el.readOnly).toBe(true);
      expect(el.className).toContain("text-muted");
      expect(el.title).toBe(TAX_LOCK_HINT);
      const hint = document.getElementById(el.getAttribute("aria-describedby")!);
      expect(hint!.textContent).toContain(TAX_LOCK_HINT);
      expect(el.closest("label")!.querySelector("[data-lock]")).not.toBeNull();
    }
    expect(TAX_LOCK_HINT).toMatch(/taxable value × GST rate/);
    expect(TAX_LOCK_HINT).toMatch(/IGST when .* differs from your company's state/);
  });

  it("updates taxable at once and tax + total after a pause, from the server", async () => {
    vi.useFakeTimers();
    vi.mocked(api.recompute).mockResolvedValue([
      storedInvoice({
        taxable_total: 1250,
        tax: { cgst: 112.5, sgst: 112.5, igst: 0, cess: 0, round_off: 0 },
      }),
    ]);
    mount(extracted);
    type("quantity-0", "12.5");
    expect(input("taxable").value).toBe("1250.00"); // qty × rate, exact
    expect(api.recompute).not.toHaveBeenCalled();
    await act(async () => {
      await vi.advanceTimersByTimeAsync(PREVIEW_DELAY_MS);
    });
    expect(api.recompute).toHaveBeenCalledTimes(1);
    const [sent] = vi.mocked(api.recompute).mock.calls[0][0];
    expect(sent.items[0]).toMatchObject({ quantity: 12.5, taxable_value: 1250 });
    expect(input("cgst").value).toBe("112.5");
    expect(input("total").value).toBe("1475.00");
    expect(api.putExtraction).not.toHaveBeenCalled();
  });

  it("re-previews tax when the GST rate changes, sending the new rate", async () => {
    vi.useFakeTimers();
    vi.mocked(api.recompute).mockResolvedValue([
      storedInvoice({
        tax: { cgst: 25, sgst: 25, igst: 0, cess: 0, round_off: 0 },
      }),
    ]);
    mount(extracted);
    type("gst-0", "5");
    await act(async () => {
      await vi.advanceTimersByTimeAsync(PREVIEW_DELAY_MS);
    });
    const [sent] = vi.mocked(api.recompute).mock.calls[0][0];
    expect(sent.items[0].gst_rate).toBe(5);
    expect(input("total").value).toBe("1050.00");
  });

  it("goes back at once when nothing changed", async () => {
    const confirm = vi.spyOn(window, "confirm");
    mount(extracted);
    await click("Back to document");
    expect(confirm).not.toHaveBeenCalled();
    expect(onBack).toHaveBeenCalled();
  });

  it("asks before going back over unsaved changes", async () => {
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(false);
    mount(extracted);
    type("party_name", "Acme Steel");
    expect(onDirty).toHaveBeenLastCalledWith(true);
    await click("Back to document");
    expect(confirm.mock.calls[0][0]).toMatch(/^Discard changes\?/);
    expect(onBack).not.toHaveBeenCalled();
    confirm.mockReturnValue(true);
    await click("Back to document");
    expect(onBack).toHaveBeenCalled();
  });

  it("saves only the edited fields, and a blanked field as an empty string", async () => {
    const saved = documentDetail({ status: "reviewed" });
    vi.mocked(api.putExtraction).mockResolvedValue(saved);
    mount(extracted);
    type("party_name", "Acme Steel");
    type("invoice_number", "");
    await click("Save corrections");
    expect(api.putExtraction).toHaveBeenCalledWith("d1", [
      { party_name: "Acme Steel", invoice_number: "" },
    ]);
    expect(onSaved).toHaveBeenCalledWith(saved);
  });

  it("shows a plain-string refusal and stays open", async () => {
    vi.mocked(api.putExtraction).mockRejectedValue(
      new api.ApiError("a 'bridged' document cannot be reviewed", 409, "x")
    );
    mount(extracted);
    await click("Save corrections");
    expect(alerts()).toEqual(["a 'bridged' document cannot be reviewed"]);
    expect(onSaved).not.toHaveBeenCalled();
  });

  it("does not send an unreadable amount", async () => {
    mount(extracted);
    type("total", "eleven");
    await click("Save corrections");
    expect(api.putExtraction).not.toHaveBeenCalled();
    expect(host.textContent).toContain("Enter the invoice total");
  });

  it("flags an extracted document edited into a duplicate", async () => {
    vi.mocked(api.putExtraction).mockRejectedValue(
      new api.ApiError("That conflicts…", 409, {
        code: "duplicate",
        message: "…",
        original: { id: "d0", filename: "first.pdf", status: "extracted" },
      })
    );
    mount(extracted);
    type("invoice_number", "INV1");
    await click("Save corrections");
    expect(alerts()[0]).toContain("Duplicate of first.pdf");
    expect(onSaved).not.toHaveBeenCalled();
  });
});

describe("Fix & re-check", () => {
  it("titles and labels the editor for a rejected duplicate", () => {
    mount(rejected);
    expect(host.querySelector("h3")!.textContent).toBe(
      "✎ Fix & re-check rejected document"
    );
    expect(button("Save & re-check")).toBeTruthy();
  });

  it("hands a clean re-check back to the panel", async () => {
    const saved = documentDetail({ status: "reviewed" });
    vi.mocked(api.putExtraction).mockResolvedValue(saved);
    mount(rejected);
    type("invoice_number", "A-1B");
    await click("Save & re-check");
    expect(api.putExtraction).toHaveBeenCalledWith("d1", [
      { invoice_number: "A-1B" },
    ]);
    expect(onSaved).toHaveBeenCalledWith(saved);
  });

  it("stays in the editor when still a duplicate, linking the original", async () => {
    vi.mocked(api.putExtraction).mockRejectedValue(
      new api.ApiError("That conflicts…", 409, {
        code: "duplicate",
        message: "Invoice 'A-1' … is already in 'first.pdf'.",
        original: { id: "d0", filename: "first.pdf", status: "extracted" },
      })
    );
    mount(rejected);
    await click("Save & re-check");
    expect(alerts()).toHaveLength(1);
    expect(alerts()[0]).toContain("Still a duplicate of first.pdf");
    expect(onSaved).not.toHaveBeenCalled();
    expect(input("invoice_number")).toBeTruthy(); // still editing
    await click("Open the original");
    expect(onOpen).toHaveBeenCalledWith("d0");
  });

  it("marks the blank GSTIN / invoice no. when the identity is required", async () => {
    vi.mocked(api.putExtraction).mockRejectedValue(
      new api.ApiError("Please check…", 422, {
        code: "identity_required",
        message:
          "Enter the supplier GSTIN and invoice number to re-check this document.",
      })
    );
    mount(rejected);
    type("party_gstin", "");
    await click("Save & re-check");
    expect(vi.mocked(api.putExtraction).mock.calls[0][1]).toEqual([
      { party_gstin: "" },
    ]);
    expect(input("party_gstin").getAttribute("aria-invalid")).toBe("true");
    // only the blank field is marked
    expect(input("invoice_number").getAttribute("aria-invalid")).not.toBe("true");
    expect(alerts()).toEqual([
      "Enter the supplier GSTIN and invoice number to re-check this document.",
    ]);
    expect(onSaved).not.toHaveBeenCalled();
  });
});

describe("OcrEditor lines (plan 0019 RL2)", () => {
  const save = async () => {
    vi.mocked(api.putExtraction).mockResolvedValue(extracted);
    await click("Save corrections");
  };
  const sentItems = () =>
    vi.mocked(api.putExtraction).mock.calls[0][1][0].items!;
  const removes = () =>
    [...host.querySelectorAll("button")].filter((b) =>
      b.textContent?.startsWith("Remove line")
    );

  it("adds two lines, focusing each, and saves three", async () => {
    mount(extracted);
    expect(removes()).toHaveLength(0);
    await click("+ Add line");
    expect(document.activeElement).toBe(input("hsn-1"));
    expect(api.putExtraction).not.toHaveBeenCalled(); // Add never submits
    expect(input("taxable-0").value).toBe("1000");
    type("item-1", "Rope");
    await click("+ Add line");
    expect(document.activeElement).toBe(input("hsn-2"));
    type("item-2", "Twine");
    await save();
    expect(sentItems().map((i) => i.description)).toEqual([
      "Steel rod",
      "Rope",
      "Twine",
    ]);
  });

  it("removes a line and saves the rest", async () => {
    mount(extracted);
    await click("+ Add line");
    type("item-1", "Rope");
    type("taxable-1", "200");
    expect(removes()).toHaveLength(2);
    await act(async () => removes()[0].click());
    expect(removes()).toHaveLength(0);
    expect(input("taxable").value).toBe("200.00");
    await save();
    expect(sentItems().map((i) => [i.description, i.taxable_value])).toEqual([
      ["Rope", 200],
    ]);
  });

  it("previews tax again after a removal", async () => {
    vi.useFakeTimers();
    vi.mocked(api.recompute).mockResolvedValue([storedInvoice()]);
    mount(extracted);
    await click("+ Add line");
    await act(async () => removes()[1].click());
    await act(async () => {
      await vi.advanceTimersByTimeAsync(PREVIEW_DELAY_MS);
    });
    expect(api.recompute).toHaveBeenCalledTimes(1);
  });

  it("clears field errors when the lines change", async () => {
    mount(extracted);
    type("quantity-0", "ten");
    await click("Save corrections");
    expect(host.textContent).toContain("Enter a number, like 10 or 2.5");
    await click("+ Add line");
    expect(host.textContent).not.toContain("Enter a number, like 10 or 2.5");
    await click("Save corrections");
    expect(host.textContent).toContain("Enter a number, like 10 or 2.5");
    expect(api.putExtraction).not.toHaveBeenCalled();
  });
});
