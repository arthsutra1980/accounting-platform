import { useState } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import * as api from "@/lib/api";
import { ApiError } from "@/lib/api/errors";
import {
  readStatementParams,
  statementQuery,
  type StatementParams,
} from "@/lib/masters";
import { LEDGERS } from "@/test/fixtures/books";
import { FY_NEXT, FY_OPEN } from "@/test/fixtures/company";
import { M7_STATEMENT } from "@/test/fixtures/masters";
import { S_GROUPS, S_LEDGERS } from "@/test/fixtures/sundry";
import { $, button, choose, click, host, mount, type, unmount } from "@/test/dom";

import { LedgerStatementView } from "./ledger-statement";

vi.mock("@/lib/api", async (original) => ({
  ...(await original<typeof import("@/lib/api")>()),
  getLedgerStatement: vi.fn(),
  listAccountGroups: vi.fn(),
  listFinancialYears: vi.fn(),
  listLedgers: vi.fn(),
}));
vi.mock("@/lib/auth/auth-context", () => ({
  useAuth: () => ({
    activeCompany: { id: "c1", name: "Sunrise Enterprise", role: "auditor" },
    activeOrg: null,
  }),
}));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

const S = M7_STATEMENT.statement;
const seen: StatementParams[] = [];

/** Holds the URL state the way the route does, recording every change. */
function Harness({ initial }: { initial: StatementParams }) {
  const [params, setParams] = useState(initial);
  return (
    <LedgerStatementView
      params={params}
      onChange={(next) => {
        seen.push(next);
        setParams(next);
      }}
    />
  );
}
const P = (over: Partial<StatementParams> = {}): StatementParams => ({
  ledger: "l-hdfc",
  group: "",
  fy: "",
  from: "",
  to: "",
  ...over,
});

beforeEach(() => {
  seen.length = 0;
  vi.mocked(api.getLedgerStatement).mockReset().mockResolvedValue(S);
  vi.mocked(api.listFinancialYears)
    .mockReset()
    .mockResolvedValue([FY_OPEN, FY_NEXT]);
  vi.mocked(api.listLedgers).mockReset().mockResolvedValue(LEDGERS);
  vi.mocked(api.listAccountGroups).mockReset().mockResolvedValue([]);
});
afterEach(() => unmount());

const rowCells = (sel: string) =>
  [...host.querySelectorAll(`tr[data-row="${sel}"]`)].map((r) =>
    [...r.querySelectorAll("td")].map((c) => c.textContent)
  );

describe("Ledger statement (FE5)", () => {
  it("renders the server's opening, rows, running balance, totals and closing", async () => {
    await mount(<Harness initial={P()} />);
    expect(api.getLedgerStatement).toHaveBeenCalledWith("l-hdfc", {
      fyId: null,
      from: null,
      to: null,
    });
    expect(host.querySelector("h1")!.textContent).toBe("HDFC Bank");
    expect(rowCells("opening")).toEqual([
      ["1-Apr-2026", "—", "Opening balance", "", "", "₹20,000.00 Dr"],
    ]);
    const rows = rowCells("entry");
    expect(rows).toHaveLength(3);
    expect(rows[2]).toEqual([
      "1-Dec-2026",
      "PY0001Payment",
      "Office Rent",
      "Payment – Office Rent",
      "—",
      "₹25,000.00",
      "₹5,000.00 Cr",
    ]);
    expect(rowCells("totals")[0].slice(1, 3)).toEqual(["₹3,000.00", "₹28,000.00"]);
    expect(rowCells("closing")[0][1]).toBe("₹5,000.00 Cr");
  });

  it("links voucher numbers and mutes a cancelled voucher with a pill", async () => {
    await mount(<Harness initial={P()} />);
    const links = [...host.querySelectorAll('tr[data-row="entry"] a')];
    expect(links[0].getAttribute("href")).toBe("/books/vouchers/v-rc");
    const cancelled = host.querySelectorAll('tr[data-row="entry"]')[0];
    expect(cancelled.className).toContain("opacity-70");
    expect(cancelled.textContent).toContain("Cancelled");
    expect(host.querySelectorAll('tr[data-row="entry"]')[1].textContent).not.toContain(
      "Cancelled"
    );
  });

  it("search hides rows only; opening, totals and closing stay the server's", async () => {
    await mount(<Harness initial={P()} />);
    await type("search", "rent");
    expect(rowCells("entry")).toHaveLength(1);
    expect(rowCells("opening")[0][5]).toBe("₹20,000.00 Dr");
    expect(rowCells("totals")[0].slice(1, 3)).toEqual(["₹3,000.00", "₹28,000.00"]);
    expect(rowCells("closing")[0][1]).toBe("₹5,000.00 Cr");
    await type("search", "nothing like it");
    expect(host.textContent).toContain("No entries in this range match");
    expect(api.getLedgerStatement).toHaveBeenCalledTimes(1);
  });

  it("puts ledger, year and dates in the URL state and refetches", async () => {
    await mount(<Harness initial={P({ from: "2026-10-01" })} />);
    expect(rowCells("opening")[0][2]).toBe("Opening balance"); // S.from is the FY start
    await choose("ledger", "l-cgst");
    expect(seen.at(-1)).toEqual(P({ ledger: "l-cgst", from: "2026-10-01" }));
    await type("to", "2026-12-31");
    expect(seen.at(-1)).toEqual(
      P({ ledger: "l-cgst", from: "2026-10-01", to: "2026-12-31" })
    );
    expect(api.getLedgerStatement).toHaveBeenLastCalledWith("l-cgst", {
      fyId: null,
      from: "2026-10-01",
      to: "2026-12-31",
    });
    // a new year resets the dates to its full range
    await choose("fy", "fy-2");
    expect(seen.at(-1)).toEqual(P({ ledger: "l-cgst", fy: "fy-2" }));
    await click(button("Clear"));
    expect(seen.at(-1)).toEqual(P({ ledger: "l-cgst", fy: "fy-2" }));
  });

  it("says Brought forward when the range starts after the year start", async () => {
    vi.mocked(api.getLedgerStatement).mockResolvedValue({
      ...S,
      from: "2026-10-01",
    });
    await mount(<Harness initial={P({ from: "2026-10-01" })} />);
    expect(rowCells("opening")[0][2]).toBe("Brought forward");
  });

  it("asks for a ledger when none is chosen", async () => {
    await mount(<Harness initial={P({ ledger: "" })} />);
    expect(host.textContent).toContain("Pick a ledger");
    expect(api.getLedgerStatement).not.toHaveBeenCalled();
  });

  it("shows an unknown ledger as an error state (404)", async () => {
    vi.mocked(api.getLedgerStatement).mockRejectedValue(
      new ApiError("Ledger not found", 404, "Ledger not found")
    );
    await mount(<Harness initial={P({ ledger: "l-gone" })} />);
    expect(host.textContent).toContain("Can't show this statement");
    expect(host.textContent).toContain("Ledger not found");
    expect($('select[name="ledger"]')!.querySelector('option[value="l-gone"]')).not.toBeNull();
  });

  it("shows the server's 422 message", async () => {
    const msg = "Too many entries for one page; choose a shorter date range";
    vi.mocked(api.getLedgerStatement).mockRejectedValue(new ApiError(msg, 422, msg));
    await mount(<Harness initial={P()} />);
    expect(host.textContent).toContain(msg);
  });

  it("shows the set-up-books hint without a financial year", async () => {
    vi.mocked(api.listFinancialYears).mockResolvedValue([]);
    vi.mocked(api.getLedgerStatement).mockRejectedValue(
      new ApiError("This company has no financial year yet", 409, "x")
    );
    await mount(<Harness initial={P()} />);
    expect(host.textContent).toContain("This company has no financial year");
  });
});

describe("readStatementParams", () => {
  it("reads the URL, dropping malformed dates", () => {
    const q = new URLSearchParams("ledger=l-1&fy=fy-1&from=2026-04-01&to=31-03-2027");
    expect(readStatementParams(q)).toEqual({
      ledger: "l-1",
      group: "",
      fy: "fy-1",
      from: "2026-04-01",
      to: "",
    });
  });
});

describe("statement ?group= (plan 0016 FE1)", () => {
  it.each([
    ["group=g-cred", { group: "g-cred", ledger: "" }],
    ["group=g-cred&ledger=l-vijay", { group: "g-cred", ledger: "l-vijay" }],
  ])("round-trips ?%s", (query, expected) => {
    const params = readStatementParams(new URLSearchParams(query));
    expect(params).toMatchObject(expected);
    expect(readStatementParams(new URLSearchParams(statementQuery(params)))).toEqual(
      params
    );
    expect(new URLSearchParams(statementQuery(params)).size).toBe(
      new URLSearchParams(query).size
    );
  });
});

describe("Ledger picker with party sub-groups (plan 0016 FE2)", () => {
  beforeEach(() => {
    vi.mocked(api.listLedgers).mockResolvedValue(S_LEDGERS);
    vi.mocked(api.listAccountGroups).mockResolvedValue(S_GROUPS);
  });
  const picker = () => $<HTMLSelectElement>('select[name="ledger"]')!;
  const optgroups = () =>
    [...picker().querySelectorAll("optgroup")].map((g) => [
      g.label,
      [...g.querySelectorAll("option")].map((o) => o.textContent),
    ]);
  const selected = () => picker().selectedOptions[0];

  it("lists the sub-groups under their parents and no parties or control ledgers", async () => {
    await mount(<Harness initial={P({ ledger: "" })} />);
    expect(optgroups()).toEqual([
      ["Current Assets", ["Office Deposit", "Sundry Debtors ›"]],
      ["Current Liabilities", ["Sundry Creditors ›"]],
      ["Duties & Taxes", ["Input CGST"]],
    ]);
    expect(picker().value).toBe("");
  });

  it("choosing a sub-group sets ?group= and clears the ledger; a ledger clears the group", async () => {
    await mount(<Harness initial={P({ ledger: "l-cgst" })} />);
    await choose("ledger", "group:g-cred");
    expect(seen.at(-1)).toEqual(P({ ledger: "", group: "g-cred" }));
    expect(picker().value).toBe("group:g-cred");
    await choose("ledger", "l-deposit");
    expect(seen.at(-1)).toEqual(P({ ledger: "l-deposit" }));
  });

  it.each([
    ["l-vijay", "Vijay Traders"],
    ["l-creditors", "Sundry Creditors"],
  ])("still shows %s from the URL as selected", async (ledger, name) => {
    await mount(<Harness initial={P({ ledger, group: "g-cred" })} />);
    expect(picker().value).toBe(ledger);
    expect(selected().textContent).toBe(name);
    expect(selected().closest("optgroup")!.label).toBe("Sundry Creditors");
  });

  it("holds an option for a group it doesn't list", async () => {
    await mount(<Harness initial={P({ ledger: "", group: "g-gone" })} />);
    expect(picker().value).toBe("group:g-gone");
    expect(selected().textContent).toBe("This group");
  });
});
