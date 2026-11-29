/**
 * Money from the accounting engine arrives as decimal STRINGS ("59000.00",
 * ADR-0021). It is never turned into a float here: formatting works on the
 * digits, and the few sums a screen needs are done in integer paise (BigInt).
 */

export interface Money {
  /** exact value in paise; null when the string isn't a 2-dp decimal */
  paise: bigint | null;
  /** "₹1,22,562.00" (en-IN grouping), or "—" when unreadable */
  formatted: string;
  isZero: boolean;
}

const DECIMAL = /^(-?)(\d+)(?:\.(\d+))?$/;
const ZERO = BigInt(0);

/** en-IN grouping: the last three digits, then pairs. */
function groupIndian(digits: string): string {
  if (digits.length <= 3) return digits;
  const head = digits.slice(0, -3).replace(/\B(?=(\d{2})+(?!\d))/g, ",");
  return `${head},${digits.slice(-3)}`;
}

export function money(value: string): Money {
  const m = DECIMAL.exec(value.trim());
  if (!m) return { paise: null, formatted: "—", isZero: false };
  const [, sign, rawInt, rawFrac = ""] = m;
  const int = rawInt.replace(/^0+(?=\d)/, "");
  // pad to 2 dp, and never round away extra digits
  const frac = rawFrac.replace(/0+$/, "").padEnd(2, "0");
  const isZero = !/[1-9]/.test(int + frac);
  const magnitude = frac.length === 2 ? BigInt(int + frac) : null;
  return {
    paise: magnitude === null ? null : sign ? -magnitude : magnitude,
    formatted: `${sign && !isZero ? "-" : ""}₹${groupIndian(int)}.${frac}`,
    isZero,
  };
}

/** Exact sum in paise; null if any amount is unreadable. */
export function sumPaise(values: string[]): bigint | null {
  let total = ZERO;
  for (const v of values) {
    const { paise } = money(v);
    if (paise === null) return null;
    total += paise;
  }
  return total;
}

/** Paise back to the engine's decimal-string form. */
export function paiseToDecimal(paise: bigint): string {
  const negative = paise < ZERO;
  const digits = (negative ? -paise : paise).toString().padStart(3, "0");
  return `${negative ? "-" : ""}${digits.slice(0, -2)}.${digits.slice(-2)}`;
}
