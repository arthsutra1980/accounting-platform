import { describe, expect, it } from "vitest";

import { GSTR1, MONTHLY, QUARTERLY } from "@/test/fixtures/gst";

import {
  gstr1Columns,
  isQuarterKey,
  pickPeriod,
  readGstParams,
  sectionTotals,
} from "./gst";

const q = (s: string) => new URLSearchParams(s);

describe("GST URL params", () => {
  it("reads a known tab and period key, drops garbage", () => {
    expect(readGstParams(q("tab=gstr3b&period=2026-27-Q1&fy=f1"))).toEqual({
      fy: "f1",
      tab: "gstr3b",
      period: "2026-27-Q1",
      party: "",
      rate: "",
    });
    const bad = readGstParams(q("tab=nope&period=junk&rate=x"));
    expect(bad).toMatchObject({ tab: "gstr1", period: "", rate: "" });
    expect(readGstParams(q("period=2026-05&rate=18")).period).toBe("2026-05");
  });
});

describe("period picker", () => {
  it("monthly: the month containing today, else the last", () => {
    expect(pickPeriod(MONTHLY.periods, "", "2026-05-17")).toBe("2026-05");
    expect(pickPeriod(MONTHLY.periods, "", "2027-02-01")).toBe("2026-06");
  });
  it("quarterly keys are <FY label>-Q<n>", () => {
    expect(pickPeriod(QUARTERLY.periods, "", "2026-05-17")).toBe("2026-27-Q1");
    expect(pickPeriod(QUARTERLY.periods, "", "2026-11-02")).toBe("2026-27-Q3");
    expect(QUARTERLY.periods.map((p) => isQuarterKey(p.key))).toEqual([
      true,
      true,
      true,
      true,
    ]);
    expect(isQuarterKey("2026-05")).toBe(false);
  });
  it("an explicit choice wins; an empty list has none", () => {
    expect(pickPeriod(MONTHLY.periods, "2026-04", "2026-05-17")).toBe("2026-04");
    expect(pickPeriod([], "", "2026-05-17")).toBe("");
  });
});

describe("GSTR-1 layout", () => {
  it("lays the exemp section out from its rows", () => {
    expect(gstr1Columns("exemp", GSTR1.sections.exemp).map((c) => c.key)).toEqual([
      "description",
      "nil_rated",
    ]);
    expect(gstr1Columns("exemp", GSTR1.sections.exemp)[1].kind).toBe("money");
  });
  it("totals: the server's when sent, else the exact sum of the rows", () => {
    expect(sectionTotals(GSTR1, "b2b", GSTR1.sections.b2b)?.cgst).toBe("9000.00");
    // b2cs has no server total: 50,000 − 10,000, credit-note row negative
    expect(sectionTotals(GSTR1, "b2cs", GSTR1.sections.b2cs)).toEqual({
      taxable: "40000.00",
      igst: "0.00",
      cgst: "350.00",
      sgst: "350.00",
      cess: "0.00",
    });
    expect(sectionTotals(GSTR1, "docs", GSTR1.sections.docs)).toBeNull();
    expect(sectionTotals(GSTR1, "b2cl", [])).toBeNull();
  });
});
