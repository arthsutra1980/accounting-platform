import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import * as api from "@/lib/api";
import { ApiError } from "@/lib/api/errors";
import { G1_GROUPS } from "@/test/fixtures/account-groups";
import { button, choose, click, host, mount, submit, type, unmount } from "@/test/dom";

import { AccountGroupsView } from "./account-groups";

vi.mock("@/lib/api", async (original) => ({
  ...(await original<typeof import("@/lib/api")>()),
  listAccountGroups: vi.fn(),
  createAccountGroup: vi.fn(),
  updateAccountGroup: vi.fn(),
  deleteAccountGroup: vi.fn(),
}));
const auth = vi.hoisted(() => ({ role: "accountant" as string | null }));
vi.mock("@/lib/auth/auth-context", () => ({
  useAuth: () => ({
    activeCompany: { id: "c1", name: "Sunrise Enterprise", role: auth.role },
    activeOrg: null,
  }),
}));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

beforeEach(() => {
  auth.role = "accountant";
  vi.mocked(api.listAccountGroups).mockReset().mockResolvedValue(G1_GROUPS);
  vi.mocked(api.createAccountGroup).mockReset().mockResolvedValue(G1_GROUPS[0]);
  vi.mocked(api.updateAccountGroup).mockReset().mockResolvedValue(G1_GROUPS[0]);
  vi.mocked(api.deleteAccountGroup).mockReset().mockResolvedValue(undefined);
});
afterEach(() => unmount());

const row = (id: string) =>
  host.querySelector<HTMLTableRowElement>(`tr[data-group="${id}"]`)!;
const cells = (id: string) =>
  [...row(id).querySelectorAll("td")].slice(0, 4).map((c) => c.textContent);
const actions = (id: string) =>
  [...row(id).querySelectorAll("button")].map((b) => b.textContent?.trim());
const action = (id: string, label: string) => button(label, row(id))!;
const dialog = () => host.querySelector<HTMLElement>('[role="dialog"]');
const dialogForm = () => dialog()!.querySelector("form");
const alertText = () => dialog()!.querySelector('[role="alert"]')?.textContent;

describe("Account groups (plan 0015 B7)", () => {
  it("renders the tree with natures and direct counts", async () => {
    await mount(<AccountGroupsView />);
    expect(
      [...host.querySelectorAll("tbody tr")].map((r) => [
        r.getAttribute("data-group"),
        r.getAttribute("data-depth"),
      ])
    ).toEqual([
      ["g-ca", "0"],
      ["g-cash", "1"],
      ["g-indirect", "0"],
      ["g-branch", "1"],
      ["g-rent", "2"],
      ["g-travel", "1"],
    ]);
    expect(cells("g-branch")).toEqual(["Branch Expenses", "Expense", "2", "1"]);
  });

  it("locks built-ins: lock tooltip, no rename/move/delete", async () => {
    await mount(<AccountGroupsView />);
    expect(row("g-indirect").querySelector('[title="Built-in"]')).not.toBeNull();
    expect(row("g-branch").querySelector('[title="Built-in"]')).toBeNull();
    expect(actions("g-indirect")).toEqual(["New sub-group"]);
    expect(actions("g-branch")).toEqual([
      "New sub-group",
      "Rename",
      "Move",
      "Delete",
    ]);
  });

  it("turns actions off with the reason as a tooltip", async () => {
    await mount(<AccountGroupsView />);
    const off = (id: string, label: string) => {
      const b = action(id, label);
      return b.getAttribute("aria-disabled") === "true" ? b.title : null;
    };
    expect(off("g-cash", "New sub-group")).toBe(
      "Cash-in-Hand can't have sub-groups"
    );
    expect(off("g-branch", "Move")).toBe(
      "Branch Expenses has posted entries under it; it can't be moved"
    );
    const full = "Move or delete its ledgers and sub-groups first";
    expect(off("g-branch", "Delete")).toBe(full);
    expect(off("g-travel", "Delete")).toBe(full); // ledgers only
    expect(off("g-travel", "Move")).toBeNull();
    expect(off("g-rent", "Delete")).toBeNull();

    await click(action("g-cash", "New sub-group"));
    await click(action("g-branch", "Move"));
    await click(action("g-branch", "Delete"));
    expect(dialog()).toBeNull();
  });

  it("creates a sub-group with the row as parent, never sending a nature", async () => {
    await mount(<AccountGroupsView />);
    await click(action("g-indirect", "New sub-group"));
    expect(dialog()!.textContent).toContain("Nature: Expense");
    await submit(dialogForm());
    expect(alertText()).toBe("Give the group a name.");
    await type("groupName", "  Office ");
    await submit(dialogForm());
    expect(api.createAccountGroup).toHaveBeenCalledWith({
      name: "Office",
      parent_id: "g-indirect",
    });
    expect(dialog()).toBeNull();
    expect(api.listAccountGroups).toHaveBeenCalledTimes(2);
  });

  it("shows the server's refusal as returned and stays open", async () => {
    const said = 'A group named "Travel" already exists';
    vi.mocked(api.createAccountGroup).mockRejectedValue(
      new ApiError(said, 409, said)
    );
    await mount(<AccountGroupsView />);
    await click(action("g-indirect", "New sub-group"));
    await type("groupName", "travel");
    await submit(dialogForm());
    expect(alertText()).toBe(said);
  });

  it("renames, and does nothing when the name is unchanged", async () => {
    await mount(<AccountGroupsView />);
    await click(action("g-travel", "Rename"));
    await submit(dialogForm());
    expect(api.updateAccountGroup).not.toHaveBeenCalled();
    await click(action("g-travel", "Rename"));
    await type("groupName", "Travel & Lodging");
    await submit(dialogForm());
    expect(api.updateAccountGroup).toHaveBeenCalledWith("g-travel", {
      name: "Travel & Lodging",
    });
  });

  it("moves only to groups G3 allows", async () => {
    vi.mocked(api.listAccountGroups).mockResolvedValue(
      G1_GROUPS.map((g) => (g.id === "g-branch" ? { ...g, used: false } : g))
    );
    await mount(<AccountGroupsView />);
    await click(action("g-branch", "Move"));
    const values = [...dialog()!.querySelectorAll("option")].map((o) => o.value);
    // not itself, its child, its current parent, or Cash-in-Hand
    expect(values).toEqual(["", "g-ca", "g-travel"]);
    await choose("parentId", "g-ca");
    await submit(dialogForm());
    expect(api.updateAccountGroup).toHaveBeenCalledWith("g-branch", {
      parent_id: "g-ca",
    });
  });

  it("deletes an empty group, showing a 422/409 detail if refused", async () => {
    const said = "Move or delete its ledgers and sub-groups first";
    vi.mocked(api.deleteAccountGroup).mockRejectedValueOnce(
      new ApiError(said, 409, said)
    );
    await mount(<AccountGroupsView />);
    await click(action("g-rent", "Delete"));
    await submit(dialogForm());
    expect(alertText()).toBe(said);
    await submit(dialogForm());
    expect(api.deleteAccountGroup).toHaveBeenLastCalledWith("g-rent");
    expect(dialog()).toBeNull();
  });

  it.each(["data_entry_operator", "auditor"])(
    "shows only the tree to %s",
    async (role) => {
      auth.role = role;
      await mount(<AccountGroupsView />);
      expect(host.querySelectorAll("tbody tr")).toHaveLength(6);
      expect(host.querySelectorAll("button")).toHaveLength(0);
      expect(row("g-ca").querySelector('[title="Built-in"]')).not.toBeNull();
    }
  );
});
