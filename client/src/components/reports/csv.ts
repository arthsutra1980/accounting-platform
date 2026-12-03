/**
 * CSV built from API data, never from the DOM (plan 0014 D11): plain numbers,
 * every cell quoted, and text that a spreadsheet would read as a formula is
 * prefixed with an apostrophe.
 */

export type CsvValue = string | number | null | undefined;

const NUMERIC = /^-?\d+(\.\d+)?$/;
const FORMULA_START = /^[=+\-@\t\r]/;

/** One quoted CSV cell, formula-injection guarded. */
export function csvCell(value: CsvValue): string {
  const text = value === null || value === undefined ? "" : String(value);
  const safe =
    FORMULA_START.test(text) && !NUMERIC.test(text) ? `'${text}` : text;
  return `"${safe.replace(/"/g, '""')}"`;
}

export const toCsv = (rows: CsvValue[][]) =>
  rows.map((r) => r.map(csvCell).join(",")).join("\r\n");

/** "day-book_Sunrise_Enterprise_2026-04-01_2027-03-31.csv" */
export const csvFilename = (...parts: (string | null | undefined)[]) =>
  `${parts
    .filter(Boolean)
    .map((p) => p!.trim().replace(/[^\p{L}\p{N}-]+/gu, "_"))
    .join("_")}.csv`;

export function downloadCsv(filename: string, rows: CsvValue[][]) {
  // the BOM makes Excel read the file as UTF-8
  const blob = new Blob(["﻿", toCsv(rows)], {
    type: "text/csv;charset=utf-8",
  });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}
