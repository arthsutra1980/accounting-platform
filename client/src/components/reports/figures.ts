/** Formatting of the server's report figures. Nothing is computed. */
import { money } from "@/lib/money";

export const isNegative = (value: string) =>
  money(value).formatted.startsWith("-");

/** For a line whose label already says which way it goes ("Net loss"). */
export const magnitude = (value: string) =>
  money(value).formatted.replace(/^-/, "");
