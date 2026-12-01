import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { EntryBuilder } from "@/components/entry/entry-builder";
import * as api from "@/lib/api";
import { ENTRY_LEDGERS } from "@/test/fixtures/entry";
import { $, button, click, host, mount, unmount } from "@/test/dom";

import { BooksReady, SetUpBooksHint } from "./books-hints";

vi.mock("@/lib/api", async (original) => ({
  ...(await original<typeof import("@/lib/api")>()),
  listFinancialYears: vi.fn(),
  listLedgers: vi.fn(),
}));
const auth = vi.hoisted(() => ({ role: "finance_manager" as string | null }));
vi.mock("@/lib/auth/auth-context", () => ({
  useAuth: () => ({
    activeCompany: { id: "c1", name: "Co", role: auth.role },
    activeOrg: null,
  }),
}));
vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }) }));

beforeEach(() => {
  auth.role = "finance_manager";
  vi.mocked(api.listFinancialYears).mockReset().mockResolvedValue([]);
  vi.mocked(api.listLedgers).mockReset().mockResolvedValue(ENTRY_LEDGERS);
});
afterEach(() => unmount());

describe("no-books states (FE7)", () => {
  it("periods:manage gets a Set up books link to Settings → Financial years", async () => {
    await mount(<SetUpBooksHint what="yet" />);
    const link = $<HTMLAnchorElement>("a")!;
    expect(link.textContent).toBe("Set up books");
    expect(link.getAttribute("href")).toBe("/settings?tab=financial-years");
  });

  it("others are told to ask their admin", async () => {
    auth.role = "accountant";
    await mount(<SetUpBooksHint what="yet" />);
    expect($("a")).toBeNull();
    expect(host.textContent).toContain("Ask your admin to set up the books.");
  });

  it("New entry without a financial year shows the hint, not the builder", async () => {
    await mount(<EntryBuilder />);
    expect(host.textContent).toContain(
      "This company has no financial year yet."
    );
    expect($("a")!.getAttribute("href")).toBe("/settings?tab=financial-years");
    expect(host.querySelector('[name="date"]')).toBeNull();
  });
});

describe("onboarding done step (FE7)", () => {
  it("shows the FY the company was created with", async () => {
    const onContinue = vi.fn();
    await mount(
      <BooksReady
        year={{
          id: "fy-1",
          start_date: "2026-04-01",
          end_date: "2027-03-31",
          label: "FY 2026-27",
          status: "open",
        }}
        onContinue={onContinue}
      />
    );
    expect(host.textContent).toContain("Your books are ready");
    expect(host.textContent).toContain("FY 2026-27");
    expect($("a")!.getAttribute("href")).toBe("/settings?tab=opening-balances");
    await click(button("Go to the inbox"));
    expect(onContinue).toHaveBeenCalled();
  });

  it("without a year (older backend) points to Set up books", async () => {
    await mount(<BooksReady year={null} onContinue={vi.fn()} />);
    expect($("a")!.getAttribute("href")).toBe("/settings?tab=financial-years");
  });
});
