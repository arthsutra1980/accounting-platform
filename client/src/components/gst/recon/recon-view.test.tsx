import { act, useState } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import * as api from "@/lib/api";
import { ApiError } from "@/lib/api/errors";
import { readReconParams, type ReconParams } from "@/lib/gst-recon";
import { FY_OPEN } from "@/test/fixtures/company";
import { MONTHLY } from "@/test/fixtures/gst";
import {
  DETAIL,
  MATCHED,
  MISMATCH,
  NOT_IN_BOOKS,
  NOT_IN_PORTAL,
  OLDER_RUN,
  RUN,
  SUGGESTED,
} from "@/test/fixtures/gst-recon";
import { $, button, choose, click, flush, host, mount, submit, type, unmount } from "@/test/dom";

import { ReconView } from "./recon-view";

vi.mock("@/lib/api", async (original) => ({
  ...(await original<typeof import("@/lib/api")>()),
  getGstPeriods: vi.fn(),
  listFinancialYears: vi.fn(),
  listReconRuns: vi.fn(),
  getReconRun: vi.fn(),
  createReconRun: vi.fn(),
  postReconAction: vi.fn(),
}));
const auth = vi.hoisted(() => ({ role: "accountant" }));
vi.mock("@/lib/auth/auth-context", () => ({
  useAuth: () => ({
    activeCompany: { id: "c1", name: "Sunrise Enterprise", role: auth.role },
    activeOrg: null,
  }),
}));

const P = (s = "") => readReconParams(new URLSearchParams(s));
let last: ReconParams;
function Harness({ start = P() }: { start?: ReconParams }) {
  const [params, setParams] = useState(start);
  return (
    <ReconView
      params={params}
      onChange={(next) => {
        last = next;
        setParams(next);
      }}
      today={() => "2026-05-17"}
    />
  );
}
const rows = () => [...host.querySelectorAll("tr[data-result]")] as HTMLElement[];
const row = (id: string) => host.querySelector(`tr[data-result="${id}"]`) as HTMLElement;
const actionsOf = (id: string) =>
  [...row(id).querySelectorAll("[data-action]")].map((b) => b.getAttribute("data-action"));
const tab = (label: string) =>
  [...host.querySelectorAll('[role="tab"]')].find((t) =>
    t.textContent?.startsWith(label)
  ) as HTMLElement;
const dialog = () => host.querySelector('[role="dialog"]') as HTMLElement | null;

beforeEach(() => {
  auth.role = "accountant";
  vi.mocked(api.getGstPeriods).mockReset().mockResolvedValue(MONTHLY);
  vi.mocked(api.listFinancialYears).mockReset().mockResolvedValue([FY_OPEN]);
  vi.mocked(api.listReconRuns).mockReset().mockResolvedValue([RUN, OLDER_RUN]);
  vi.mocked(api.getReconRun).mockReset().mockResolvedValue(DETAIL);
  vi.mocked(api.createReconRun).mockReset().mockResolvedValue({ ...RUN, id: "run-3" });
  vi.mocked(api.postReconAction).mockReset().mockResolvedValue({});
});
afterEach(() => unmount());

describe("runs list", () => {
  it("lists the period's runs newest first and opens the latest by default", async () => {
    await mount(<Harness />);
    expect(api.listReconRuns).toHaveBeenCalledWith("2026-05");
    const runs = [...host.querySelectorAll("tr[data-run]")].map((r) => r.getAttribute("data-run"));
    expect(runs).toEqual(["run-2", "run-1"]);
    expect(api.getReconRun).toHaveBeenCalledWith("run-2", expect.anything());
    expect(host.textContent).toContain("GSTR-2A-May.xlsx");
  });

  it("opens another run from the list", async () => {
    await mount(<Harness />);
    await click(button("Open", host.querySelector('tr[data-run="run-1"]')!));
    expect(last.run).toBe("run-1");
    expect(api.getReconRun).toHaveBeenLastCalledWith("run-1", expect.anything());
  });

  it("says so when the period has no run, and shows no results", async () => {
    vi.mocked(api.listReconRuns).mockResolvedValue([]);
    await mount(<Harness />);
    expect($("[data-no-runs]")!.textContent).toContain("No reconciliation run for this period");
    expect(api.getReconRun).not.toHaveBeenCalled();
  });

  it("follows the period picker", async () => {
    await mount(<Harness />);
    await choose("period", "2026-04");
    expect(api.listReconRuns).toHaveBeenLastCalledWith("2026-04");
  });
});

describe("summary cards", () => {
  it("show the six ITC figures with the per-head split", async () => {
    await mount(<Harness />);
    const card = (l: string) => $(`[data-card="${l}"]`)!;
    expect(card("ITC per books").querySelector("[data-total]")!.textContent).toBe("₹1,000.00");
    expect(card("ITC per portal").querySelector("[data-total]")!.textContent).toBe("₹1,000.00");
    expect(card("Eligible to claim").querySelector("[data-total]")!.textContent).toBe("₹600.00");
    expect(card("At risk (not in portal)").querySelector("[data-total]")!.textContent).toBe("₹180.00");
    expect(card("Amount mismatch").querySelector("[data-total]")!.textContent).toBe("₹5.00");
    const nb = card("In portal, not in books");
    expect(nb.querySelector("[data-total]")!.textContent).toBe("₹100.00");
    expect(nb.querySelector("[data-heads]")!.textContent).toContain("IGST ₹100.00");
    expect(nb.querySelector("[data-heads]")!.textContent).toContain("CGST ₹0.00");
  });
});

describe("outcome tabs and filters", () => {
  it("show counts from the run and query by outcome", async () => {
    await mount(<Harness />);
    const count = (l: string) => tab(l).querySelector("[data-count]")!.textContent;
    expect(count("All")).toBe("6");
    expect(count("Matched")).toBe("2");
    expect(count("Suggested")).toBe("1");
    expect(count("In books, not in portal")).toBe("1");
    await click(tab("Amount mismatch"));
    expect(last.outcome).toBe("amount_mismatch");
    expect(api.getReconRun).toHaveBeenLastCalledWith(
      "run-2",
      expect.objectContaining({ outcome: "amount_mismatch", page: 1 })
    );
  });

  it("sends the flag and search text, restarting at page 1", async () => {
    await mount(<Harness start={P("page=3")} />);
    await choose("flag", "rate_derived");
    expect(last).toMatchObject({ flag: "rate_derived", page: 1 });
    expect(api.getReconRun).toHaveBeenLastCalledWith(
      "run-2",
      expect.objectContaining({ flag: "rate_derived" })
    );
    await type(host.querySelector<HTMLInputElement>('input[name="q"]')!, " MI Sales ");
    await submit($("form:not([aria-label])")!);
    expect(last.q).toBe("MI Sales");
    expect(api.getReconRun).toHaveBeenLastCalledWith(
      "run-2",
      expect.objectContaining({ q: "MI Sales", flag: "rate_derived" })
    );
  });

  it("pages through results", async () => {
    vi.mocked(api.getReconRun).mockResolvedValue({
      ...DETAIL,
      results: { items: DETAIL.results.items, total: 120 },
    });
    await mount(<Harness />);
    expect($("[data-pager]")!.textContent).toContain("Page 1 of 3");
    await click(button("Next", $("[data-pager]")!));
    expect(api.getReconRun).toHaveBeenLastCalledWith("run-2", expect.objectContaining({ page: 2 }));
  });
});

describe("results table", () => {
  it("shows portal and book side by side with per-head differences, flags and state", async () => {
    await mount(<Harness />);
    expect(rows().length).toBe(5);
    const m = row(MISMATCH.id);
    const cells = [...m.querySelectorAll("td")];
    // supplier, doc, taxable, igst, cgst, sgst, cess, outcome, state, actions
    expect(cells[0].textContent).toContain("Bolt Supplies");
    expect(cells[0].textContent).toContain("29BBBBB2222B1Z2");
    expect(cells[4].querySelector("[data-portal]")!.textContent).toBe("₹90.00");
    expect(cells[4].querySelector("[data-book]")!.textContent).toBe("₹92.50");
    expect(cells[4].querySelector("[data-diff]")!.textContent).toContain("-₹2.50");
    // a head that agrees shows no difference
    expect(cells[2].querySelector("[data-diff]")).toBeNull();
    expect(m.querySelector('[data-flag="period_mismatch"]')!.textContent).toBe("Period mismatch");
    expect(m.querySelector("[data-state]")!.textContent).toBe("Open");
    expect(row(MATCHED.id).textContent).toContain("Normalised no.");
  });

  it("E-C7: marks a book voucher under reverse charge", async () => {
    vi.mocked(api.getReconRun).mockResolvedValue({
      ...DETAIL,
      results: {
        ...DETAIL.results,
        items: DETAIL.results.items.map((r) =>
          r.id === MISMATCH.id && r.book ? { ...r, book: { ...r.book, reverse_charge: true } } : r
        ),
      },
    });
    await mount(<Harness />);
    expect(row(MISMATCH.id).querySelector("[data-book-rcm]")!.textContent).toBe("RCM");
    expect(row(MATCHED.id).querySelector("[data-book-rcm]")).toBeNull();
  });

  it("links the book side to its voucher", async () => {
    await mount(<Harness />);
    const a = row(MISMATCH.id).querySelector("a")!;
    expect(a.getAttribute("href")).toBe("/books/vouchers/v-2");
    expect(row(NOT_IN_BOOKS.id).querySelector("a")).toBeNull();
  });
});

describe("row actions by outcome", () => {
  it("offers exactly what the contract allows", async () => {
    await mount(<Harness />);
    expect(actionsOf(SUGGESTED.id)).toEqual(["accept", "reject", "resolve", "ignore"]);
    expect(actionsOf(MISMATCH.id)).toEqual(["resolve", "ignore"]);
    expect(actionsOf(NOT_IN_PORTAL.id)).toEqual(["link", "resolve", "ignore"]);
    expect(actionsOf(NOT_IN_BOOKS.id)).toEqual(["link", "resolve", "ignore"]);
    expect(actionsOf(MATCHED.id)).toEqual([]);
  });

  it("accept posts at once, without a note", async () => {
    await mount(<Harness />);
    await click(row(SUGGESTED.id).querySelector('[data-action="accept"]') as HTMLElement);
    expect(api.postReconAction).toHaveBeenCalledWith("run-2", "res-suggested", { action: "accept" });
    expect(dialog()).toBeNull();
  });

  it("resolve and ignore need a note", async () => {
    await mount(<Harness />);
    await click(row(MISMATCH.id).querySelector('[data-action="resolve"]') as HTMLElement);
    expect(dialog()).not.toBeNull();
    const save = button("Save", dialog()!) as HTMLButtonElement;
    expect(save.disabled).toBe(true);
    await submit(dialog()!.querySelector("form"));
    expect(api.postReconAction).not.toHaveBeenCalled();
    await type(dialog()!.querySelector("textarea") as unknown as HTMLInputElement, "  Supplier agreed rounding ");
    expect((button("Save", dialog()!) as HTMLButtonElement).disabled).toBe(false);
    await click(button("Save", dialog()!));
    expect(api.postReconAction).toHaveBeenCalledWith("run-2", "res-mismatch", {
      action: "resolve",
      note: "Supplier agreed rounding",
    });
    expect(dialog()).toBeNull();

    await click(row(MISMATCH.id).querySelector('[data-action="ignore"]') as HTMLElement);
    expect((button("Save", dialog()!) as HTMLButtonElement).disabled).toBe(true);
  });

  it("shows the server's 409 for a wrong action", async () => {
    vi.mocked(api.postReconAction).mockRejectedValue(
      new ApiError("Cannot accept a matched result", 409, "Cannot accept a matched result")
    );
    await mount(<Harness />);
    await click(row(SUGGESTED.id).querySelector('[data-action="accept"]') as HTMLElement);
    expect($("[data-action-error]")!.textContent).toBe("Cannot accept a matched result");
  });

  it("keeps a note dialog open with the 409 inside it", async () => {
    vi.mocked(api.postReconAction).mockRejectedValue(
      new ApiError("A note is required", 422, "A note is required")
    );
    await mount(<Harness />);
    await click(row(MISMATCH.id).querySelector('[data-action="ignore"]') as HTMLElement);
    await type(dialog()!.querySelector("textarea") as unknown as HTMLInputElement, "x");
    await click(button("Save", dialog()!));
    expect(dialog()!.textContent).toContain("A note is required");
  });

  it("hides every action for a role that cannot write", async () => {
    auth.role = "auditor";
    await mount(<Harness />);
    expect(host.querySelectorAll("[data-action]").length).toBe(0);
    expect($('[data-section="upload"]')).toBeNull();
    expect($("[data-read-only]")).not.toBeNull();
    expect(rows().length).toBe(5);
  });
});

describe("link picker", () => {
  const sameGstinPortal = { ...NOT_IN_BOOKS, id: "res-notbooks-2" };
  const otherGstinPortal = {
    ...NOT_IN_BOOKS,
    id: "res-other",
    portal: { ...NOT_IN_BOOKS.portal!, supplier_gstin: "99ZZZZZ0000Z1Z9" },
  };
  beforeEach(() => {
    vi.mocked(api.getReconRun).mockImplementation(async (_id, q) =>
      q?.outcome === "missing_in_books"
        ? {
            ...DETAIL,
            results: { items: [sameGstinPortal, otherGstinPortal], total: 2 },
          }
        : q?.outcome === "missing_in_portal"
          ? { ...DETAIL, results: { items: [NOT_IN_PORTAL], total: 1 } }
          : DETAIL
    );
  });

  it("from a book-only row lists only same-GSTIN portal rows and links via the portal result", async () => {
    await mount(<Harness />);
    await click(row(NOT_IN_PORTAL.id).querySelector('[data-action="link"]') as HTMLElement);
    expect(api.getReconRun).toHaveBeenCalledWith(
      "run-2",
      expect.objectContaining({ outcome: "missing_in_books", q: "29AAAAA1111A1Z1" })
    );
    const select = dialog()!.querySelector("select") as HTMLSelectElement;
    expect([...select.options].map((o) => o.value)).toEqual(["", "res-notbooks-2"]);
    expect((button("Link", dialog()!) as HTMLButtonElement).disabled).toBe(true);
    await choose("link_candidate", "res-notbooks-2");
    await click(button("Link", dialog()!));
    expect(api.postReconAction).toHaveBeenCalledWith("run-2", "res-notbooks-2", {
      action: "link",
      voucher_id: "v-4",
    });
  });

  it("from a portal-only row lists book-only items and sends their voucher", async () => {
    await mount(<Harness />);
    await click(row(NOT_IN_BOOKS.id).querySelector('[data-action="link"]') as HTMLElement);
    expect(api.getReconRun).toHaveBeenCalledWith(
      "run-2",
      expect.objectContaining({ outcome: "missing_in_portal", q: "29AAAAA1111A1Z1" })
    );
    await choose("link_candidate", "res-risk");
    await click(button("Link", dialog()!));
    expect(api.postReconAction).toHaveBeenCalledWith("run-2", "res-notbooks", {
      action: "link",
      voucher_id: "v-4",
    });
  });

  it("says when nothing is unmatched for the GSTIN", async () => {
    vi.mocked(api.getReconRun).mockImplementation(async (_id, q) =>
      q?.outcome ? { ...DETAIL, results: { items: [], total: 0 } } : DETAIL
    );
    await mount(<Harness />);
    await click(row(NOT_IN_PORTAL.id).querySelector('[data-action="link"]') as HTMLElement);
    expect(dialog()!.textContent).toContain("Nothing unmatched for this GSTIN");
  });
});

describe("upload form", () => {
  const form = () => $('form[aria-label="Upload portal file"]') as HTMLFormElement;
  async function pick(file: File | null) {
    const input = form().querySelector('input[type="file"]') as HTMLInputElement;
    Object.defineProperty(input, "files", { value: file ? [file] : [], configurable: true });
    act(() => {
      input.dispatchEvent(new Event("change", { bubbles: true }));
    });
    await flush();
  }

  it("refuses an empty or non-xlsx submission without calling the server", async () => {
    await mount(<Harness />);
    await submit(form());
    expect(form().textContent).toContain("Choose the portal Excel");
    await pick(new File(["x"], "notes.csv"));
    await submit(form());
    expect(form().textContent).toContain(".xlsx");
    await pick(new File(["x"], "a.xlsx"));
    await type("tolerance", "500");
    await submit(form());
    expect(form().textContent).toContain("0 to 100");
    expect(api.createReconRun).not.toHaveBeenCalled();
  });

  it("uploads the file for the picked period as GSTR-2A with the options, then opens the new run", async () => {
    await mount(<Harness />);
    await choose("period", "2026-04");
    const file = new File(["x"], "GSTR-2A-Apr.xlsx");
    await pick(file);
    await type("tolerance", "2.5");
    await type("date_window_days", "10");
    await submit(form());
    expect(api.createReconRun).toHaveBeenCalledWith({
      file,
      period: "2026-04",
      sourceKind: "gstr2a",
      tolerance: "2.5",
      dateWindowDays: "10",
    });
    expect(last.run).toBe("run-3");
  });

  it("shows the server's reason when the file has no readable document", async () => {
    vi.mocked(api.createReconRun).mockRejectedValue(
      new ApiError("Please check", 422, "No readable GST document found in the file")
    );
    await mount(<Harness />);
    await pick(new File(["x"], "a.xlsx"));
    await submit(form());
    expect($("[data-upload-error]")!.textContent).toBe("No readable GST document found in the file");
  });
});
