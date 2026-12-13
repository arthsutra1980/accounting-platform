import { describe, expect, it } from "vitest";

import { buildReviewIssues } from "./review-issues";
import type { Exception_, Severity } from "@/lib/api/types";
import { utkalExceptions } from "@/test/fixtures/review";

const ex = (
  code: string,
  severity: Severity = "warning",
  message = "server says"
): Exception_ => ({ code, severity, message });

const codes = (rows: { codes: string[] }[]) => rows.map((r) => r.codes);

describe("buildReviewIssues", () => {
  it("turns the UTKAL AUTO set into a note, 2 fixes, 1 check, 1 optional", () => {
    const m = buildReviewIssues(utkalExceptions);
    expect(m.rootCause?.title).toBe(
      "The total was read, but not the line items"
    );
    expect(m.rootCause?.codes).toEqual([
      "NO_LINE_ITEMS",
      "TOTAL_MISMATCH",
      "GST_MISMATCH",
    ]);
    expect(codes(m.fix)).toEqual([
      ["COMPANY_NOT_ON_INVOICE"],
      ["INVALID_PLACE_OF_SUPPLY", "TAXABILITY_UNDETERMINED"],
    ]);
    expect(m.fix[0].detail).toBe(
      "Your GSTIN (21AAACN1234A1Z5) isn't on it; it shows 27AAAPZ1234C1ZV."
    );
    expect(m.fix[0].actions.map((a) => a.kind)).toEqual(["discard", "edit"]);
    expect(codes(m.check)).toEqual([["NO_LINE_ITEMS"]]);
    expect(m.check[0].actions).toEqual([
      { kind: "add-lines", label: "Add line items" },
    ]);
    expect(codes(m.optional)).toEqual([["INCOMPLETE_GSTR_PARTY_DETAILS"]]);
    expect(m.optional[0].title).toBe("Supplier pincode is missing");
  });

  it("shows one place-of-supply row, in fix if either code is an error", () => {
    const m = buildReviewIssues([
      ex("INVALID_PLACE_OF_SUPPLY", "error"),
      ex("TAXABILITY_UNDETERMINED", "warning"),
    ]);
    expect(m.fix).toHaveLength(1);
    expect(m.fix[0].title).toBe("Place of supply is missing");
    expect(m.fix[0].severity).toBe("error");
    expect(m.check).toEqual([]);
    expect(
      buildReviewIssues([ex("INVALID_PLACE_OF_SUPPLY", "error")]).fix
    ).toHaveLength(1);
  });

  it("keeps mismatches as ordinary rows when the lines were read", () => {
    const m = buildReviewIssues([ex("TOTAL_MISMATCH"), ex("GST_MISMATCH")]);
    expect(m.rootCause).toBeUndefined();
    expect(codes(m.check)).toEqual([["TOTAL_MISMATCH"], ["GST_MISMATCH"]]);
  });

  it("names the matching company", () => {
    const m = buildReviewIssues(utkalExceptions, {
      matchingCompany: { name: "Narsingh" },
    });
    expect(m.fix[0].detail).toBe(
      "It looks like Narsingh's invoice. Discard it here and upload it under Narsingh."
    );
  });

  it("shows an unknown code with the server message, by severity", () => {
    const m = buildReviewIssues([
      ex("BRAND_NEW", "error", "Something new."),
      ex("BRAND_NEW", "error", "Something else."),
      ex("OTHER_NEW", "info", "Just so you know."),
    ]);
    expect(m.fix.map((r) => r.title)).toEqual([
      "Check this invoice",
      "Check this invoice",
    ]);
    expect(m.fix.map((r) => r.detail)).toEqual([
      "Something new.",
      "Something else.",
    ]);
    expect(m.optional[0].detail).toBe("Just so you know.");
  });

  it("is empty without exceptions", () => {
    expect(buildReviewIssues([])).toEqual({
      fix: [],
      check: [],
      optional: [],
    });
  });

  it.each([
    "COMPANY_GST_INVALID",
    "COMPANY_REG_TYPE_MISSING",
    "COMPANY_NOT_ON_INVOICE",
    "INVALID_PARTY_GSTIN",
    "INVALID_PLACE_OF_SUPPLY",
    "TAXABILITY_UNDETERMINED",
    "MISSING_INVOICE_NUMBER",
    "MISSING_INVOICE_DATE",
    "DUPLICATE_DOCUMENT",
    "MISSING_TAXABLE_VALUE",
    "GST_RATE_MISMATCH",
    "WRONG_TAX_HEAD",
    "GST_MISMATCH",
    "BLOCKED_ITC",
    "NO_LINE_ITEMS",
    "INCOMPLETE_GSTR_PARTY_DETAILS",
    "TOTAL_MISMATCH",
    "STOCK_UNIT_CONFLICT",
    "DUPLICATE_INVOICE",
    "REVERSE_CHARGE",
    "LLM_READ_UNAVAILABLE",
    "NEGATIVE_STOCK_POSSIBLE",
  ])("has plain copy for %s", (code) => {
    for (const severity of ["error", "warning"] as const) {
      const m = buildReviewIssues([ex(code, severity)]);
      const [row] = [...m.fix, ...m.check, ...m.optional];
      expect(row.title).not.toBe("");
      expect(row.title).not.toBe("Check this invoice");
      expect(row.detail).not.toBe("");
    }
  });
});

describe("TAXABILITY_UNDETERMINED names the input that is missing", () => {
  const taxability = ex("TAXABILITY_UNDETERMINED", "error");
  const reading = (
    direction: string,
    place_of_supply_code = "",
    party_state_code = ""
  ) => ({ reading: { direction, place_of_supply_code, party_state_code } });

  it("asks for sale or purchase when the direction is unset", () => {
    const m = buildReviewIssues([taxability], reading("unknown", "21", "21"));
    expect(m.fix).toHaveLength(1);
    expect(m.fix[0].title).toBe("Sale or purchase isn't set");
    expect(m.fix[0].actions).toEqual([
      { kind: "edit", field: "direction", label: "Set sale or purchase" },
    ]);
  });

  it("joins the wrong-company row when that row already offers sale or purchase", () => {
    const m = buildReviewIssues(utkalExceptions, reading("unknown"));
    expect(codes(m.fix)).toEqual([
      ["COMPANY_NOT_ON_INVOICE", "TAXABILITY_UNDETERMINED"],
      ["INVALID_PLACE_OF_SUPPLY"],
    ]);
    expect(m.fix[0].title).toBe("This invoice may belong to another company");
    expect(m.fix[1].title).toBe("Place of supply is missing");
  });

  it("asks for place of supply when it is blank", () => {
    const m = buildReviewIssues([taxability], reading("purchase", "", ""));
    expect(m.fix[0].title).toBe("Place of supply is missing");
    expect(m.fix[0].actions[0]).toMatchObject({
      field: "place_of_supply_code",
    });
  });

  it("merges with an invalid place of supply even when a code is set", () => {
    const m = buildReviewIssues(
      [ex("INVALID_PLACE_OF_SUPPLY", "error"), taxability],
      reading("sale", "99", "")
    );
    expect(codes(m.fix)).toEqual([
      ["INVALID_PLACE_OF_SUPPLY", "TAXABILITY_UNDETERMINED"],
    ]);
  });

  it("asks for the party state when direction and place of supply are set", () => {
    const m = buildReviewIssues([taxability], reading("sale", "21", ""));
    expect(m.fix[0].title).toBe("Party state is missing");
    expect(m.fix[0].actions[0]).toMatchObject({ field: "party_state_code" });
  });

  it("keeps a merged row in fix when the row's own code is only a warning", () => {
    const m = buildReviewIssues(
      [ex("COMPANY_NOT_ON_INVOICE", "warning"), taxability],
      reading("unknown")
    );
    expect(m.check).toHaveLength(0);
    expect(m.fix).toHaveLength(1);
    expect(m.fix[0].severity).toBe("error");
  });
});
