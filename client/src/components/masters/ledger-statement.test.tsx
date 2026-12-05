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
import { S_GROUPS, S_LEDGERS, S_PARTIES } from "@/test/fixtures/sundry";
import { $, button, choose, click, host, mount, type, unmount } from "@/test/dom";

import { LedgerStatementView } from "./ledger-statement";

vi.mock("@/lib/api", async (original) => ({
  ...(await original<typeof import("@/lib/api")>()),
  getLedgerStatement: vi.fn(),
  listAccountGroups: vi.fn(),
  listFinancialYears: vi.fn(),
  listLedgers: vi.fn(),
  listParties: vi.fn(),
}));
const auth = vi.hoisted(() => ({ company: true }));
vi.mock("@/lib/auth/auth-context", () => ({
  useAuth: () => ({
    activeCompany: auth.company
      ? { id: "c1", name: "Sunrise Enterprise", role: "auditor" }
      : null,
    activeOrg: null,
  }),
}));
// the sub-group list borrows the Parties page's pill, whose module routes
vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }) }));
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
  auth.company = true;
  vi.mocked(api.listParties).mockReset().mockResolvedValue(S_PARTIES);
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

describe("Sub-group party list (plan 0016 FE3)", () => {
  beforeEach(() => {
    vi.mocked(api.listLedgers).mockResolvedValue(S_LEDGERS);
    vi.mocked(api.listAccountGroups).mockResolvedValue(S_GROUPS);
  });
  const G = (group = "g-cred") => <Harness initial={P({ ledger: "", group })} />;
  const rows = () =>
    [...host.querySelectorAll("tbody tr")].map((r) =>
      [...r.querySelectorAll("td")].map((c) => c.textContent)
    );
  const row = (selector: string) => $<HTMLElement>(selector);

  it("lists the suppliers by name under the control ledger, with M2 balances", async () => {
    await mount(G());
    expect($("h1")!.textContent).toBe("Sundry Creditors");
    expect(host.textContent).toContain(
      `Current Liabilities · ${FY_OPEN.label}. Pick a party to see its statement.`
    );
    expect(rows()).toEqual([
      ["Sundry Creditors — entries with no party name"],
      ["Narsingh Prasad Bishnu Prasad", "—", "₹700.00 CrWe owe them"],
      ["Vijay Traders", "27AAAAA0000A1Z5", "₹320.00 DrAdvance paid"],
    ]);
    expect(api.listParties).toHaveBeenCalledWith(null);
    expect(api.getLedgerStatement).not.toHaveBeenCalled();
    expect($<HTMLSelectElement>('select[name="ledger"]')!.value).toBe("group:g-cred");
  });

  it("lists the customers for Sundry Debtors", async () => {
    await mount(G("g-deb"));
    expect(rows().map((r) => r[0])).toEqual([
      "Sundry Debtors — entries with no party name",
      "ABC Retailers",
    ]);
  });

  it("searches by name or GSTIN on screen", async () => {
    await mount(G());
    await type("search", "27aaaaa");
    expect(rows().map((r) => r[0])).toEqual([
      "Sundry Creditors — entries with no party name",
      "Vijay Traders",
    ]);
    await type("search", "narsingh");
    expect(rows()[1][0]).toBe("Narsingh Prasad Bishnu Prasad");
    await type("search", "zzz");
    expect(host.textContent).toContain("No suppliers match");
    expect(api.listParties).toHaveBeenCalledTimes(1);
  });

  it.each([
    ['tr[data-party="p-vijay"]', "l-vijay"],
    ['tr[data-row="control"]', "l-creditors"],
  ])("opens %s's statement, and the back link returns to the list", async (sel, id) => {
    await mount(G());
    await click(row(`${sel} button`));
    expect(seen.at(-1)).toEqual(P({ ledger: id, group: "g-cred" }));
    expect(api.getLedgerStatement).toHaveBeenCalledWith(id, {
      fyId: null,
      from: null,
      to: null,
    });
    await click(button("← Sundry Creditors"));
    expect(seen.at(-1)).toEqual(P({ ledger: "", group: "g-cred" }));
    expect(row('tr[data-party="p-vijay"]')).not.toBeNull();
  });

  it("has no back link on a statement opened without a group", async () => {
    await mount(<Harness initial={P()} />);
    expect(button("←")).toBeUndefined();
  });

  it("refetches balances when the year changes", async () => {
    await mount(G());
    vi.mocked(api.listParties).mockResolvedValue({
      ...S_PARTIES,
      fy_id: "fy-2",
      suppliers: [{ ...S_PARTIES.suppliers[0], closing_net: "-50.00" }],
    });
    await choose("fy", "fy-2");
    expect(seen.at(-1)).toEqual(P({ ledger: "", group: "g-cred", fy: "fy-2" }));
    expect(api.listParties).toHaveBeenLastCalledWith("fy-2");
    expect(rows()[1][2]).toContain("₹50.00 Cr");
    expect(host.textContent).toContain(FY_NEXT.label);
  });

  it.each([
    ["g-cred", "No suppliers yet"],
    ["g-deb", "No customers yet"],
  ])("says when %s has no parties, keeping the control ledger", async (group, title) => {
    vi.mocked(api.listParties).mockResolvedValue({
      fy_id: "fy-1",
      customers: [],
      suppliers: [],
    });
    await mount(G(group));
    expect(host.textContent).toContain(title);
    expect($('a[href="/masters/parties"]')).not.toBeNull();
    expect(row('tr[data-row="control"]')).not.toBeNull();
  });

  it("asks for a company", async () => {
    auth.company = false;
    await mount(G());
    expect(host.textContent).toContain("Select a company");
    expect(api.listParties).not.toHaveBeenCalled();
  });

  it("shows the set-up-books hint without a financial year", async () => {
    vi.mocked(api.listFinancialYears).mockResolvedValue([]);
    vi.mocked(api.listParties).mockRejectedValue(
      new ApiError("This company has no financial year yet", 409, "x")
    );
    await mount(G());
    expect(host.textContent).toContain("This company has no financial year");
  });

  it("shows a skeleton while loading", async () => {
    vi.mocked(api.listParties).mockReturnValue(new Promise(() => {}));
    await mount(G());
    expect($("table")).toBeNull();
    expect($(".animate-pulse")).not.toBeNull();
  });

  it("offers a retry after a failure", async () => {
    vi.mocked(api.listParties).mockRejectedValueOnce(new ApiError("boom", 500, "x"));
    await mount(G());
    expect(host.textContent).toContain("Couldn't load the parties");
    await click(button("Try again"));
    expect(row('tr[data-party="p-vijay"]')).not.toBeNull();
  });

  it("says when the URL's group isn't a party sub-group", async () => {
    await mount(G("g-tax"));
    expect(host.textContent).toContain("Can't show this group");
  });
});
