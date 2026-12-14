import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { EntryBuilder } from "@/components/entry/entry-builder";
import * as api from "@/lib/api";
import { ENTRY_LEDGERS } from "@/test/fixtures/entry";
import { $, host, mount, unmount } from "@/test/dom";

import { SetUpBooksHint } from "./books-hints";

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
