import { useState } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import * as api from "@/lib/api";
import { readGstParams, type GstParams } from "@/lib/gst";
import { FY_OPEN } from "@/test/fixtures/company";
import {
  EXCEPTIONS,
  GSTR1,
  GSTR3B,
  MONTHLY,
  GSTR3B_RCM,
  OUTPUT_REGISTER,
  QUARTERLY,
} from "@/test/fixtures/gst";
import { $, button, choose, click, host, mount, unmount } from "@/test/dom";

import { GstView } from "./gst-view";

vi.mock("@/lib/api", async (original) => ({
  ...(await original<typeof import("@/lib/api")>()),
  getGstPeriods: vi.fn(),
  getGstr1: vi.fn(),
  getGstr3b: vi.fn(),
  getGstRegister: vi.fn(),
  getGstExceptions: vi.fn(),
  listFinancialYears: vi.fn(),
  listParties: vi.fn(),
}));
vi.mock("@/lib/auth/auth-context", () => ({
  useAuth: () => ({
    activeCompany: { id: "c1", name: "Sunrise Enterprise", role: "auditor" },
    activeOrg: null,
  }),
}));

const P = (s = "") => readGstParams(new URLSearchParams(s));
let last: GstParams;
function Harness({ start = P() }: { start?: GstParams }) {
  const [params, setParams] = useState(start);
  return (
    <GstView
      params={params}
      onChange={(next) => {
        last = next;
        setParams(next);
      }}
      today={() => "2026-05-17"}
    />
  );
}
const tableRows = (id: string) =>
  [...host.querySelectorAll(`section[data-section="${id}"] tr[data-row]`)].map(
    (r) => [...r.querySelectorAll("td")].map((c) => c.textContent)
  );
const totalsRow = (id: string) =>
  [
    ...host.querySelectorAll(`section[data-section="${id}"] tr[data-totals] td`),
  ].map((c) => c.textContent);
const tab = (label: string) =>
  [...host.querySelectorAll('[role="tab"]')].find(
    (t) => t.textContent === label
  ) as HTMLElement;

beforeEach(() => {
  vi.mocked(api.getGstPeriods).mockReset().mockResolvedValue(MONTHLY);
  vi.mocked(api.getGstr1).mockReset().mockResolvedValue(GSTR1);
  vi.mocked(api.getGstr3b).mockReset().mockResolvedValue(GSTR3B);
  vi.mocked(api.getGstRegister).mockReset().mockResolvedValue(OUTPUT_REGISTER);
  vi.mocked(api.getGstExceptions).mockReset().mockResolvedValue([]);
  vi.mocked(api.listFinancialYears).mockReset().mockResolvedValue([FY_OPEN]);
  vi.mocked(api.listParties)
    .mockReset()
    .mockResolvedValue({
      customers: [{ ledger_id: "l-acme", name: "Acme Traders" }],
      suppliers: [{ ledger_id: "l-sup", name: "Bolt Supplies" }],
    } as never);
});
afterEach(() => unmount());

describe("GST period picker", () => {
  it("monthly: offers the months and opens on the one containing today", async () => {
    await mount(<Harness />);
    const select = $<HTMLSelectElement>('select[name="period"]')!;
    expect([...select.options].map((o) => o.value)).toEqual([
      "2026-04",
      "2026-05",
      "2026-06",
    ]);
    expect(select.value).toBe("2026-05");
    expect($('[data-frequency="monthly"]')).not.toBeNull();
    expect(api.getGstr1).toHaveBeenCalledWith("2026-05");
  });

  it("quarterly: offers <FY>-Q<n> keys and reports for the chosen quarter", async () => {
    vi.mocked(api.getGstPeriods).mockResolvedValue(QUARTERLY);
    await mount(<Harness />);
    const select = $<HTMLSelectElement>('select[name="period"]')!;
    expect([...select.options].map((o) => o.value)).toEqual([
      "2026-27-Q1",
      "2026-27-Q2",
      "2026-27-Q3",
      "2027-Q4",
    ]);
    expect(select.value).toBe("2026-27-Q1");
    expect($('[data-frequency="quarterly"]')).not.toBeNull();
    await choose("period", "2026-27-Q2");
    expect(api.getGstr1).toHaveBeenLastCalledWith("2026-27-Q2");
    expect(last.period).toBe("2026-27-Q2");
  });

  it("keeps a month link valid while the company files quarterly", async () => {
    vi.mocked(api.getGstPeriods).mockResolvedValue(QUARTERLY);
    await mount(<Harness start={P("period=2026-05")} />);
    const select = $<HTMLSelectElement>('select[name="period"]')!;
    expect(select.value).toBe("2026-05");
    expect(api.getGstr1).toHaveBeenCalledWith("2026-05");
  });

  it("asks /gst/periods for the chosen FY and resets the period", async () => {
    await mount(<Harness start={P("period=2026-04")} />);
    await choose("fy", "fy-1");
    expect(api.getGstPeriods).toHaveBeenLastCalledWith("fy-1");
    expect(last.period).toBe("");
  });
});

describe("GSTR-1 tab", () => {
  it("shows each section as its own table with totals", async () => {
    await mount(<Harness />);
    expect(tableRows("b2b")[0]).toEqual([
      "29BBBBB1111B1Z5",
      "Acme Traders",
      "INV-001",
      "4-May-2026",
      "₹1,18,000.00",
      "29",
      "N",
      "18",
      "₹1,00,000.00",
      "₹0.00",
      "₹9,000.00",
      "₹9,000.00",
      "₹0.00",
    ]);
    // the server's total
    expect(totalsRow("b2b")[0]).toBe("Total");
    expect(totalsRow("b2b")).toContain("₹1,00,000.00");
    // summed from rows (no server total): 50,000 − 10,000
    expect(totalsRow("b2cs")).toContain("₹40,000.00");
    expect(totalsRow("b2cs")).toContain("₹350.00");
    // empty sections say so; docs has no tax total
    expect($('section[data-section="b2cl"]')!.textContent).toContain("Nothing in this period.");
    expect(tableRows("docs")[0]).toEqual([
      "Invoices for outward supply",
      "INV-001",
      "INV-012",
      "12",
      "1",
    ]);
    expect(totalsRow("docs")).toEqual([]);
    expect(host.querySelectorAll("section[data-section]").length).toBe(9);
    expect(host.textContent).toContain("29AAAAA0000A1ZY");
  });

  it("E-C7: cess fills its column in b2b, the HSN summary and the summed footer", async () => {
    const b2b = { ...GSTR1.sections.b2b[0], cess: "1200.00" };
    vi.mocked(api.getGstr1).mockResolvedValue({
      ...GSTR1,
      totals: {},
      sections: {
        ...GSTR1.sections,
        b2b: [b2b],
        hsn_b2b: [
          { hsn: "2701", description: "Coal", uqc: "MTS", rate: "5", total_qty: "10", total_value: "11700.00",
            taxable: "10000.00", igst: "0.00", cgst: "250.00", sgst: "250.00", cess: "1200.00" },
        ],
      },
    });
    await mount(<Harness />);
    expect(tableRows("b2b")[0].at(-1)).toBe("₹1,200.00");
    expect(tableRows("hsn_b2b")[0].at(-1)).toBe("₹1,200.00");
    expect(totalsRow("b2b").at(-1)).toBe("₹1,200.00");
  });

  it("links the Excel download for the period", async () => {
    await mount(<Harness />);
    const a = $<HTMLAnchorElement>("a[data-xlsx]")!;
    expect(a.getAttribute("href")).toContain("/api/v1/gst/gstr1.xlsx?period=2026-05");
    expect(a.hasAttribute("download")).toBe(true);
  });

  it("shows the server's refusal and an error with retry", async () => {
    vi.mocked(api.getGstr1).mockRejectedValue(
      new api.ApiError("Bad period", 422, "Unknown GST period 'x'.")
    );
    await mount(<Harness />);
    expect(host.textContent).toContain("Unknown GST period 'x'.");
    vi.mocked(api.getGstr1).mockRejectedValue(new Error("boom"));
    await unmount();
    await mount(<Harness />);
    expect(host.textContent).toContain("Couldn't load GSTR-1");
  });
});

describe("GSTR-3B tab", () => {
  async function open() {
    await mount(<Harness start={P("tab=gstr3b")} />);
  }
  it("shows 3.1, 4, 5 and 6.1 and says the ITC is as per books", async () => {
    await open();
    expect(api.getGstr3b).toHaveBeenCalledWith("2026-05");
    expect($("[data-itc-basis]")!.textContent).toContain("ITC as per books");
    expect(tableRows("3.1")).toHaveLength(5);
    expect(tableRows("3.1")[0].slice(1)).toEqual([
      "₹1,00,000.00",
      "₹0.00",
      "₹9,000.00",
      "₹9,000.00",
      "₹0.00",
    ]);
    // a figure the server left out reads as blank, not as zero
    expect(tableRows("3.1")[2].slice(1, 3)).toEqual(["₹5,000.00", ""]);
    expect(tableRows("4").map((r) => r[0])).toContain("Net ITC available");
    expect(tableRows("4")[4].slice(1)).toEqual([
      "₹2,000.00",
      "₹4,000.00",
      "₹4,000.00",
      "₹0.00",
    ]);
    expect(tableRows("5")).toEqual([
      ["Inter-State supplies", "₹1,000.00"],
      ["Intra-State supplies", "₹2,500.00"],
    ]);
  });

  it("6.1 pays liability from credit, then cash, with the carry forward", async () => {
    await open();
    expect(tableRows("6.1")).toEqual([
      // a pre-E server sends no `rcm` or `paid_by.cess`: blank, and total cash = cash
      ["IGST", "₹0.00", "₹0.00", "₹0.00", "₹0.00", "", "₹0.00", "", "", "₹0.00", "₹0.00"],
      ["CGST", "₹9,000.00", "₹2,000.00", "₹4,000.00", "₹0.00", "", "₹3,000.00", "", "", "₹3,000.00", "₹0.00"],
      ["SGST", "₹9,000.00", "₹0.00", "₹0.00", "₹4,000.00", "", "₹5,000.00", "", "", "₹5,000.00", "₹0.00"],
    ]);
    expect($("a[data-xlsx]")!.getAttribute("href")).toContain(
      "/api/v1/gst/gstr3b.xlsx?period=2026-05"
    );
  });

  it("E-C7: 3.1(d) and 4(A)(3) carry the RCM figures; 6.1 adds the RCM cash and total cash", async () => {
    vi.mocked(api.getGstr3b).mockResolvedValue(GSTR3B_RCM);
    await open();
    const d = tableRows("3.1")[3];
    expect(d[0]).toContain("(d) Inward supplies (liable to reverse charge)");
    expect(d.slice(1)).toEqual(["₹10,000.00", "₹0.00", "₹250.00", "₹250.00", "₹0.00"]);
    const a3 = tableRows("4")[0];
    expect(a3[0]).toContain("(A)(3)");
    expect(a3.slice(1)).toEqual(["₹0.00", "₹250.00", "₹250.00", "₹0.00"]);
    expect(tableRows("6.1")[1]).toEqual([
      "CGST", "₹9,000.00", "₹2,000.00", "₹4,000.00", "₹0.00", "", "₹3,000.00",
      "₹250.00", "₹250.00", "₹3,250.00", "₹0.00",
    ]);
  });

  it("names the basis when reconciliation feeds the ITC", async () => {
    vi.mocked(api.getGstr3b).mockResolvedValue({
      ...GSTR3B,
      itc_basis: "reconciliation",
    });
    await open();
    expect($("[data-itc-basis]")!.textContent).toContain("as per reconciliation");
  });
});

describe("Registers", () => {
  it("renders rows (notes negative) and the filtered totals", async () => {
    await mount(<Harness start={P("tab=output")} />);
    expect(api.getGstRegister).toHaveBeenCalledWith("output", {
      period: "2026-05",
      partyLedgerId: "",
      gstRate: "",
    });
    const rows = tableRows("output");
    expect(rows).toHaveLength(2);
    expect(rows[1][0]).toBe("CRN-0001");
    expect(rows[1].at(-1)).toBe("-₹11,800.00");
    // E-C7 "Reverse charge" column (blank from a server without the field)
    expect(rows[0][6]).toBe("");
    expect(totalsRow("output")).toContain("₹1,06,200.00");
    expect(totalsRow("output")).toContain("₹90,000.00");
  });

  it("party and rate filters build the query", async () => {
    await mount(<Harness start={P("tab=output")} />);
    await choose("party", "l-acme");
    expect(api.getGstRegister).toHaveBeenLastCalledWith("output", {
      period: "2026-05",
      partyLedgerId: "l-acme",
      gstRate: "",
    });
    await choose("rate", "18");
    expect(api.getGstRegister).toHaveBeenLastCalledWith("output", {
      period: "2026-05",
      partyLedgerId: "l-acme",
      gstRate: "18",
    });
    const href = $<HTMLAnchorElement>("a[data-xlsx]")!.getAttribute("href")!;
    expect(href).toContain("/api/v1/gst/registers/output.xlsx?");
    expect(href).toContain("period=2026-05");
    expect(href).toContain("party_ledger_id=l-acme");
    expect(href).toContain("gst_rate=18");
  });

  it("the input register lists suppliers and uses the input route", async () => {
    await mount(<Harness start={P("tab=input")} />);
    const opts = [
      ...host.querySelectorAll<HTMLOptionElement>('select[name="party"] option'),
    ].map((o) => o.textContent);
    expect(opts).toEqual(["All parties", "Bolt Supplies"]);
    expect(api.getGstRegister).toHaveBeenCalledWith("input", expect.anything());
    expect($("a[data-xlsx]")!.getAttribute("href")).toContain(
      "/api/v1/gst/registers/input.xlsx"
    );
  });

  it("E-C7: the input register shows Reverse charge Yes/No per row", async () => {
    vi.mocked(api.getGstRegister).mockResolvedValue({
      ...OUTPUT_REGISTER,
      rows: [
        { ...OUTPUT_REGISTER.rows[0], reverse_charge: true },
        { ...OUTPUT_REGISTER.rows[0], voucher_id: "v-3", reverse_charge: false },
      ],
    });
    await mount(<Harness start={P("tab=input")} />);
    const head = [...host.querySelectorAll('[data-section="input"] thead th')].map(
      (th) => th.textContent
    );
    expect(head).toContain("Reverse charge");
    expect(tableRows("input").map((r) => r[6])).toEqual(["Yes", "No"]);
  });

  it("says so when nothing matches", async () => {
    vi.mocked(api.getGstRegister).mockResolvedValue({
      period: "2026-05",
      rows: [],
      totals: {},
    });
    await mount(<Harness start={P("tab=input")} />);
    expect(host.textContent).toContain("No GST entries match these filters");
  });

  it("switching tabs keeps the period", async () => {
    await mount(<Harness />);
    await click(tab("Output register"));
    expect(last.tab).toBe("output");
    expect(last.period).toBe("");
    expect(api.getGstRegister).toHaveBeenCalled();
  });
});

describe("Exceptions banner", () => {
  it("shows nothing alarming when there are none", async () => {
    await mount(<Harness />);
    expect($('[data-exceptions="0"]')!.textContent).toContain("No exceptions");
  });

  it("counts them, separates excluded from included, and lists them with links", async () => {
    vi.mocked(api.getGstExceptions).mockResolvedValue(EXCEPTIONS);
    await mount(<Harness />);
    expect(api.getGstExceptions).toHaveBeenCalledWith("2026-05");
    const banner = $('[data-exceptions="3"]')!;
    expect(banner.textContent).toContain("3 exceptions");
    expect(banner.querySelector("[data-excluded]")!.textContent).toBe("1 excluded");
    expect(banner.querySelector("[data-included]")!.textContent).toBe("2 included");
    expect($("[data-exception]")).toBeNull();
    await click(button("View list"));
    const rows = [...host.querySelectorAll("tr[data-exception]")];
    expect(rows).toHaveLength(3);
    expect(rows[0].querySelector("a")!.getAttribute("href")).toBe("/books/vouchers/v-9");
    expect(rows[0].textContent).toContain("Excluded");
    expect(rows[1].textContent).toContain("Included");
    expect(rows[1].textContent).toContain("Purchase without invoice no.");
    await click(button("Hide list"));
    expect($("[data-exception]")).toBeNull();
  });

  it("E-C7: labels the reverse-charge supplier kind", async () => {
    vi.mocked(api.getGstExceptions).mockResolvedValue([
      {
        voucher_id: "v-7",
        number: "PUR-0007",
        type: "Purchase",
        date: "2026-05-10",
        kind: "rcm_supplier_forward_charge",
        message: "Freight from a GTA booked without reverse charge",
        treatment: "included",
      },
    ]);
    await mount(<Harness />);
    await click(button("View list"));
    expect($("tr[data-exception]")!.textContent).toContain(
      "Reverse-charge supplier booked without reverse charge"
    );
  });

  it("is on every tab", async () => {
    vi.mocked(api.getGstExceptions).mockResolvedValue(EXCEPTIONS);
    await mount(<Harness start={P("tab=gstr3b")} />);
    expect($('[data-exceptions="3"]')).not.toBeNull();
  });
});

describe("States", () => {
  it("no financial year", async () => {
    vi.mocked(api.listFinancialYears).mockResolvedValue([]);
    vi.mocked(api.getGstPeriods).mockRejectedValue(
      new api.ApiError("x", 409, "No financial year")
    );
    await mount(<Harness />);
    expect(host.querySelector("table")).toBeNull();
    expect(host.textContent).toMatch(/financial year/i);
  });

  it("a year with no periods", async () => {
    vi.mocked(api.getGstPeriods).mockResolvedValue({
      frequency: "monthly",
      periods: [],
    });
    await mount(<Harness />);
    expect(host.textContent).toContain("no GST periods");
    expect(api.getGstr1).not.toHaveBeenCalled();
  });

  it("loading shows a skeleton, not a table", async () => {
    vi.mocked(api.getGstPeriods).mockReturnValue(new Promise(() => {}));
    await mount(<Harness />);
    expect(host.querySelector("table")).toBeNull();
    expect(host.querySelector('select[name="period"]')).toBeNull();
  });
});
