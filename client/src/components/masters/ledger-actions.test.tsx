import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import * as api from "@/lib/api";
import { ApiError } from "@/lib/api/errors";
import { FY_OPEN } from "@/test/fixtures/company";
import { M1_CHART, MASTER_GROUPS } from "@/test/fixtures/masters";
import { S_GROUPS } from "@/test/fixtures/sundry";
import {
  button,
  choose,
  click,
  host,
  mount,
  submit,
  type,
  unmount,
} from "@/test/dom";

import { ChartOfAccountsScreen } from "./chart-page";

vi.mock("@/lib/api", async (original) => ({
  ...(await original<typeof import("@/lib/api")>()),
  getChartOfAccounts: vi.fn(),
  listFinancialYears: vi.fn(),
  listAccountGroups: vi.fn(),
  createMasterLedger: vi.fn(),
  updateMasterLedger: vi.fn(),
  deleteMasterLedger: vi.fn(),
}));
const auth = vi.hoisted(() => ({ role: "accountant" as string | null }));
vi.mock("@/lib/auth/auth-context", () => ({
  useAuth: () => ({
    activeCompany: { id: "c1", name: "Sunrise Enterprise", role: auth.role },
    activeOrg: null,
  }),
}));
vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }) }));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

beforeEach(() => {
  auth.role = "accountant";
  vi.mocked(api.getChartOfAccounts).mockReset().mockResolvedValue(M1_CHART.chart);
  vi.mocked(api.listFinancialYears).mockReset().mockResolvedValue([FY_OPEN]);
  vi.mocked(api.listAccountGroups).mockReset().mockResolvedValue(MASTER_GROUPS);
  vi.mocked(api.createMasterLedger).mockReset();
  vi.mocked(api.updateMasterLedger).mockReset();
  vi.mocked(api.deleteMasterLedger).mockReset();
});
afterEach(() => unmount());

const actions = (ledgerId: string) =>
  [
    ...host.querySelectorAll(
      `tr[data-ledger="${ledgerId}"] td:last-child button, tr[data-ledger="${ledgerId}"] td:last-child a`
    ),
  ].map((b) => b.textContent?.trim());
const dialog = () => host.querySelector<HTMLElement>('[role="dialog"]');
const dialogForm = () => dialog()!.querySelector("form");

describe("Ledger actions (FE3)", () => {
  it("offers only what each row's M1 flags allow", async () => {
    await mount(<ChartOfAccountsScreen />);
    expect(button("New ledger")).toBeDefined();
    expect(actions("l-cash")).toEqual([]); // system
    expect(actions("l-hdfc")).toEqual(["Rename"]); // used
    expect(actions("l-acme")).toEqual(["Edit in Parties"]); // party ledger
    expect(actions("l-pgst18")).toEqual(["Delete"]); // inbox nominal, unused
    expect(actions("l-furn")).toEqual(["Rename", "Move", "Delete"]);
    expect(
      host.querySelector('tr[data-ledger="l-acme"] td:last-child a')!.getAttribute("href")
    ).toBe("/masters/parties");
  });

  it.each(["data_entry_operator", "auditor"])(
    "is read-only for %s",
    async (role) => {
      auth.role = role;
      await mount(<ChartOfAccountsScreen />);
      expect(host.querySelector("tbody tr")).not.toBeNull();
      expect(button("New ledger")).toBeUndefined();
      expect(actions("l-furn")).toEqual([]);
      expect(host.textContent).not.toContain("Edit in Parties");
    }
  );

  it("labels the Name input for screen readers", async () => {
    await mount(<ChartOfAccountsScreen />);
    await click(button("New ledger"));
    const input = dialog()!.querySelector<HTMLInputElement>('input[name="ledgerName"]')!;
    expect([...input.labels!].map((l) => l.textContent)).toEqual(["Name"]);
  });

  it("creates a ledger under a chosen group, warning for Cash-in-Hand", async () => {
    vi.mocked(api.createMasterLedger).mockResolvedValue({
      id: "l-petty",
    } as never);
    await mount(<ChartOfAccountsScreen />);
    await click(button("New ledger"));
    expect(dialog()!.textContent).toContain("Add a party");
    const opts = [...dialog()!.querySelectorAll('select[name="groupId"] option')].map(
      (o) => o.textContent
    );
    expect(opts).toContain("   Cash-in-Hand · Asset");
    await type("ledgerName", "  Petty Cash ");
    await choose("groupId", "g-cash");
    expect(dialog()!.textContent).toContain("can't go below zero");
    await submit(dialogForm());
    expect(api.createMasterLedger).toHaveBeenCalledWith({
      name: "Petty Cash",
      account_group_id: "g-cash",
    });
    expect(dialog()).toBeNull();
  });

  it("keeps the dialog open with the server's 409 message", async () => {
    vi.mocked(api.createMasterLedger).mockRejectedValue(
      new ApiError(
        "a ledger named 'Cash' already exists",
        409,
        "a ledger named 'Cash' already exists"
      )
    );
    await mount(<ChartOfAccountsScreen />);
    await click(button("New ledger"));
    await type("ledgerName", "cash");
    await choose("groupId", "g-cash");
    await submit(dialogForm());
    expect(dialog()!.textContent).toContain(
      "a ledger named 'Cash' already exists"
    );
  });

  it("explains a 403 from a stale role", async () => {
    vi.mocked(api.updateMasterLedger).mockRejectedValue(
      new ApiError("You don't have access to do that.", 403, "Forbidden")
    );
    await mount(<ChartOfAccountsScreen />);
    await click(button("Rename", host.querySelector('tr[data-ledger="l-hdfc"]')!));
    await type("ledgerName", "HDFC Current A/c");
    await submit(dialogForm());
    expect(api.updateMasterLedger).toHaveBeenCalledWith("l-hdfc", {
      name: "HDFC Current A/c",
    });
    expect(dialog()!.textContent).toContain("Your role can't change masters");
  });

  it("moves an unused ledger, warning for Bank Accounts, not offering its own group", async () => {
    vi.mocked(api.updateMasterLedger).mockResolvedValue({ id: "l-furn" } as never);
    await mount(<ChartOfAccountsScreen />);
    await click(button("Move", host.querySelector('tr[data-ledger="l-furn"]')!));
    const values = [...dialog()!.querySelectorAll('select[name="groupId"] option')].map(
      (o) => (o as HTMLOptionElement).value
    );
    expect(values).not.toContain("g-fixed");
    await choose("groupId", "g-bank");
    expect(dialog()!.textContent).toContain("overdraft only warns");
    await choose("groupId", "g-inv");
    await submit(dialogForm());
    expect(api.updateMasterLedger).toHaveBeenCalledWith("l-furn", {
      account_group_id: "g-inv",
    });
  });

  it("deletes after confirming; a 409 stays in the dialog", async () => {
    vi.mocked(api.deleteMasterLedger).mockRejectedValueOnce(
      new ApiError(
        "This ledger is in use, so it can't be deleted",
        409,
        "This ledger is in use, so it can't be deleted"
      )
    );
    await mount(<ChartOfAccountsScreen />);
    await click(button("Delete", host.querySelector('tr[data-ledger="l-furn"]')!));
    expect(dialog()!.textContent).toContain("Delete Furniture & Fixtures?");
    await submit(dialogForm());
    expect(api.deleteMasterLedger).toHaveBeenCalledWith("l-furn");
    expect(dialog()!.textContent).toContain("in use, so it can't be deleted");
  });
});

describe("Party sub-groups in the group select (plan 0016 FE4)", () => {
  const offered = () =>
    [...dialog()!.querySelectorAll('select[name="groupId"] option')].map(
      (o) => (o as HTMLOptionElement).value
    );

  it.each(["New ledger", "Move"])("%s doesn't offer them", async (action) => {
    vi.mocked(api.listAccountGroups).mockResolvedValue(S_GROUPS);
    await mount(<ChartOfAccountsScreen />);
    await click(
      action === "Move"
        ? button("Move", host.querySelector('tr[data-ledger="l-furn"]')!)
        : button(action)
    );
    expect(offered()).toEqual(["", "g-ca", "g-cl", "g-tax"]);
  });
});
