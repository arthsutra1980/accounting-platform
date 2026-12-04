import { describe, expect, it } from "vitest";

import { trailFor } from "./topbar";

describe("trailFor", () => {
  it("puts every sidebar page under its sidebar group", () => {
    const cases: [string, string, string][] = [
      ["/invoices", "Workspace", "Document inbox"],
      ["/books/trial-balance", "Books", "Trial balance"],
      ["/books/day-book", "Books", "Day book"],
      ["/books/profit-and-loss", "Books", "Profit & Loss"],
      ["/books/balance-sheet", "Books", "Balance sheet"],
      ["/books/vouchers", "Books", "Vouchers"],
      ["/books/new-entry", "Books", "New entry"],
      ["/masters/account-groups", "Masters", "Account groups"],
      ["/masters/ledger", "Masters", "Ledger"],
      ["/masters/stock-groups", "Masters", "Stock groups"],
      ["/masters/chart-of-accounts", "Masters", "Chart of accounts"],
      ["/masters/parties", "Masters", "Parties"],
      ["/users", "Administration", "Users & access"],
      ["/settings", "Administration", "Settings"],
    ];
    for (const [path, group, leaf] of cases) {
      const t = trailFor(path);
      expect([t.group, t.crumbs.at(-1)?.label]).toEqual([group, leaf]);
    }
  });
});
