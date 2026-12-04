import { describe, expect, it, vi } from "vitest";

import OldLedgerPage from "./page";

const redirect = vi.hoisted(() => vi.fn());
vi.mock("next/navigation", () => ({ redirect }));

describe("/books/ledger (moved to /masters/ledger)", () => {
  it.each([
    [{}, "/masters/ledger"],
    [
      { ledger: "l-1", fy: "fy-1", from: "2026-04-01", to: "2027-03-31" },
      "/masters/ledger?ledger=l-1&fy=fy-1&from=2026-04-01&to=2027-03-31",
    ],
    [{ ledger: ["a", "b"], fy: undefined }, "/masters/ledger?ledger=a&ledger=b"],
  ])("redirects %o to %s", async (params, to) => {
    await OldLedgerPage({ searchParams: Promise.resolve(params) });
    expect(redirect).toHaveBeenLastCalledWith(to);
  });
});
