import { describe, expect, it } from "vitest";

import { money, paiseToDecimal, sumPaise } from "./money";

describe("money", () => {
  it("formats engine strings with en-IN grouping", () => {
    expect(money("59000.00").formatted).toBe("₹59,000.00");
    expect(money("122562.00").formatted).toBe("₹1,22,562.00");
    expect(money("123456789.50").formatted).toBe("₹12,34,56,789.50");
    expect(money("999.5").formatted).toBe("₹999.50");
    expect(money("7").formatted).toBe("₹7.00");
    expect(money("-1180.00").formatted).toBe("-₹1,180.00");
  });

  it("keeps digits a float would lose", () => {
    expect(money("9007199254740993.01").formatted).toBe(
      "₹9,00,71,99,25,47,40,993.01"
    );
    expect(paiseToDecimal(sumPaise(["9007199254740993.01", "0.01"])!)).toBe(
      "9007199254740993.02"
    );
  });

  it("sums without float drift", () => {
    expect(paiseToDecimal(sumPaise(["0.10", "0.20"])!)).toBe("0.30");
    expect(paiseToDecimal(sumPaise(["-0.05"])!)).toBe("-0.05");
    expect(paiseToDecimal(sumPaise([])!)).toBe("0.00");
  });

  it("recognises zero, including negative zero", () => {
    expect(money("0.00").isZero).toBe(true);
    expect(money("-0.00").formatted).toBe("₹0.00");
    expect(money("0.01").isZero).toBe(false);
  });

  it("never rounds away or guesses", () => {
    expect(money("1.005")).toMatchObject({ formatted: "₹1.005", paise: null });
    for (const bad of ["", "abc", "1,000.00", "1e5", "NaN"]) {
      expect(money(bad)).toMatchObject({ formatted: "—", paise: null });
      expect(sumPaise(["1.00", bad])).toBeNull();
    }
  });
});
