import { describe, expect, it } from "vitest";

import { csvCell, csvFilename, toCsv } from "./csv";

describe("csvCell / toCsv (D11)", () => {
  it("guards text a spreadsheet would run as a formula", () => {
    expect(csvCell("=1+1")).toBe(`"'=1+1"`);
    expect(csvCell("@SUM(A1)")).toBe(`"'@SUM(A1)"`);
    for (const bad of ["+1+1", "-cmd", "\tx", "\rx", "-1,000", "-1.", "-"])
      expect(csvCell(bad)).toBe(`"'${bad}"`);
    expect(csvCell("a = b")).toBe('"a = b"');
  });

  it("leaves numbers alone, negative ones included", () => {
    expect(csvCell("-17100.00")).toBe('"-17100.00"');
    expect(csvCell("254880.00")).toBe('"254880.00"');
    expect(csvCell(-5)).toBe('"-5"');
  });

  it("quotes every cell and doubles quotes", () => {
    expect(csvCell('6" pipe, "blue"')).toBe('"6"" pipe, ""blue"""');
    expect(csvCell('=HYPERLINK("x")')).toBe(`"'=HYPERLINK(""x"")"`);
    expect(csvCell(null)).toBe('""');
    expect(toCsv([["a", "b\nc"], [1, undefined]])).toBe(
      '"a","b\nc"\r\n"1",""'
    );
  });

  it("builds a safe file name", () => {
    expect(csvFilename("day-book", "A/B & Co.", "2026-04-01", null)).toBe(
      "day-book_A_B_Co__2026-04-01.csv"
    );
  });
});
