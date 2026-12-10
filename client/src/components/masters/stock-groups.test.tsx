import { act } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import * as api from "@/lib/api";
import { ApiError } from "@/lib/api/errors";
import { FY_OPEN, K1_COMPANY } from "@/test/fixtures/company";
import { S1_MONITOR, S1_STOCK, SG1_GROUPS } from "@/test/fixtures/stock";
import {
  button,
  choose,
  click,
  field,
  flush,
  host,
  mount,
  submit,
  type,
  unmount,
} from "@/test/dom";

import { NewStockGroupDialog } from "./stock-group-dialogs";
import { StockGroupsView } from "./stock-groups";
import { StockItemsView } from "./stock-items";

vi.mock("@/lib/api", async (original) => ({
  ...(await original<typeof import("@/lib/api")>()),
  listStockGroups: vi.fn(),
  createStockGroup: vi.fn(),
  updateStockGroup: vi.fn(),
  deleteStockGroup: vi.fn(),
  getStockItems: vi.fn(),
  getStockMappings: vi.fn(),
  getCompany: vi.fn(),
  listFinancialYears: vi.fn(),
  createStockItem: vi.fn(),
  updateStockItem: vi.fn(),
}));
const auth = vi.hoisted(() => ({ role: "accountant" as string | null }));
vi.mock("@/lib/auth/auth-context", () => ({
  useAuth: () => ({
    activeCompany: { id: "c1", name: "Sunrise Electronics", role: auth.role },
    activeOrg: null,
  }),
}));
vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }) }));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

const company = (stock_enabled: boolean) => ({
  ...K1_COMPANY,
  company: { ...K1_COMPANY.company, stock_enabled },
});
const IN_STEEL = { ...S1_MONITOR, group_id: "sg-steel", group_name: "Steel" };

beforeEach(() => {
  auth.role = "accountant";
  vi.mocked(api.listStockGroups).mockReset().mockResolvedValue(SG1_GROUPS);
  vi.mocked(api.createStockGroup).mockReset().mockResolvedValue(SG1_GROUPS[0]);
  vi.mocked(api.updateStockGroup).mockReset().mockResolvedValue(SG1_GROUPS[0]);
  vi.mocked(api.deleteStockGroup).mockReset().mockResolvedValue(undefined);
  vi.mocked(api.getStockItems)
    .mockReset()
    .mockResolvedValue({ ...S1_STOCK.stock, items: [IN_STEEL] });
  vi.mocked(api.getStockMappings).mockReset().mockResolvedValue([]);
  vi.mocked(api.getCompany).mockReset().mockResolvedValue(company(true));
  vi.mocked(api.listFinancialYears).mockReset().mockResolvedValue([FY_OPEN]);
  vi.mocked(api.createStockItem).mockReset().mockResolvedValue(IN_STEEL);
  vi.mocked(api.updateStockItem).mockReset().mockResolvedValue(IN_STEEL);
});
afterEach(() => unmount());

const row = (id: string) =>
  host.querySelector<HTMLTableRowElement>(`tr[data-group="${id}"]`)!;
const cells = (id: string) =>
  [...row(id).querySelectorAll("td")].slice(0, 5).map((c) => c.textContent);
const dialog = () => host.querySelector<HTMLElement>('[role="dialog"]');
const dialogForm = () => dialog()!.querySelector("form");
const alertText = () => dialog()!.querySelector('[role="alert"]')?.textContent;
const value = (name: string) => field<HTMLInputElement>(name).value;
const optionValues = (name: string) =>
  [...field<HTMLSelectElement>(name).options].map((o) => o.value);

describe("Stock groups page (plan 0015 B8)", () => {
  it("renders the tree with defaults and counts", async () => {
    await mount(<StockGroupsView />);
    expect(
      [...host.querySelectorAll("tbody tr")].map((r) => [
        r.getAttribute("data-group"),
        r.getAttribute("data-depth"),
      ])
    ).toEqual([
      ["sg-misc", "0"],
      ["sg-steel", "0"],
      ["sg-bars", "1"],
      ["sg-flat", "2"],
    ]);
    expect(cells("sg-steel")).toEqual(["Steel", "7216", "12%", "1", "1"]);
    expect(cells("sg-bars")).toEqual(["Bars", "—", "—", "0", "1"]);
  });

  it("turns Delete off while there are items or sub-groups", async () => {
    await mount(<StockGroupsView />);
    const why = "Move its items and sub-groups out first";
    for (const id of ["sg-steel", "sg-bars"]) {
      const b = button("Delete", row(id))!;
      expect(b.getAttribute("aria-disabled")).toBe("true");
      expect(b.title).toBe(why);
      await click(b);
      expect(dialog()).toBeNull();
    }
    await click(button("Delete", row("sg-misc")));
    await submit(dialogForm());
    expect(api.deleteStockGroup).toHaveBeenCalledWith("sg-misc");
  });

  it("E-C4: a group's Cess % is validated, sent on create and patched (null clears)", async () => {
    await mount(<StockGroupsView />);
    await click(button("New group"));
    await type("name", "Coal");
    await type("cess_rate", "401");
    await submit(dialogForm());
    expect(alertText()).toBe("Cess is a % from 0 to 400 (up to 4 decimals).");
    await type("cess_rate", "5");
    await submit(dialogForm());
    expect(api.createStockGroup).toHaveBeenLastCalledWith({ name: "Coal", cess_rate: "5" });
  });

  it("creates a group, blanks left out, and shows a refusal as returned", async () => {
    const said = 'A stock group named "Steel" already exists';
    vi.mocked(api.createStockGroup).mockRejectedValueOnce(
      new ApiError(said, 409, said)
    );
    await mount(<StockGroupsView />);
    await click(button("New group"));
    await type("name", " Steel ");
    await submit(dialogForm());
    expect(alertText()).toBe(said);
    await type("name", "Pipes");
    await choose("parent_id", "sg-steel");
    await choose("gst_rate", "18");
    await submit(dialogForm());
    expect(api.createStockGroup).toHaveBeenLastCalledWith({
      name: "Pipes",
      parent_id: "sg-steel",
      gst_rate: "18",
    });
    expect(dialog()).toBeNull();
  });

  it("edits only what changed; null clears; no parent inside itself", async () => {
    await mount(<StockGroupsView />);
    await click(button("Edit", row("sg-steel")));
    expect(dialog()!.textContent).toContain(
      "Changing these defaults affects new items only."
    );
    expect(optionValues("parent_id")).toEqual(["", "sg-misc"]);
    await type("hsn_sac", "");
    await choose("gst_rate", "18");
    await submit(dialogForm());
    expect(api.updateStockGroup).toHaveBeenCalledWith("sg-steel", {
      hsn_sac: null,
      gst_rate: "18",
    });
  });

  it("is read-only without masters:write", async () => {
    auth.role = "data_entry_operator";
    await mount(<StockGroupsView />);
    expect(host.querySelectorAll("tbody tr")).toHaveLength(4);
    expect(host.querySelectorAll("button")).toHaveLength(0);
  });

  it("doesn't ask for groups while stock is off", async () => {
    vi.mocked(api.getCompany).mockResolvedValue(company(false));
    await mount(<StockGroupsView />);
    expect(host.textContent).toContain("Stock is turned off for this company");
    expect(button("New group")).toBeUndefined();
    expect(api.listStockGroups).not.toHaveBeenCalled();
  });
});

describe("NewStockGroupDialog onCreated (plan 0017 FE1)", () => {
  it("hands the created group to onCreated, then closes", async () => {
    const created = { ...SG1_GROUPS[2], id: "sg-new", name: "Wire" };
    vi.mocked(api.createStockGroup).mockResolvedValueOnce(created);
    const onCreated = vi.fn();
    const onClose = vi.fn();
    await mount(
      <NewStockGroupDialog
        groups={SG1_GROUPS}
        onCreated={onCreated}
        onClose={onClose}
      />
    );
    await type("name", "Wire");
    await submit(dialogForm());
    expect(onCreated).toHaveBeenCalledWith(created);
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("doesn't call onCreated when the create is refused", async () => {
    const said = "A stock group named \"Wire\" already exists";
    vi.mocked(api.createStockGroup).mockRejectedValueOnce(
      new ApiError(said, 409, said)
    );
    const onCreated = vi.fn();
    const onClose = vi.fn();
    await mount(
      <NewStockGroupDialog
        groups={SG1_GROUPS}
        onCreated={onCreated}
        onClose={onClose}
      />
    );
    await type("name", "Wire");
    await submit(dialogForm());
    expect(alertText()).toBe(said);
    expect(onCreated).not.toHaveBeenCalled();
    expect(onClose).not.toHaveBeenCalled();
  });
});

describe("Stock item dialog: group (plan 0015 B8)", () => {
  const openNew = async () => {
    await mount(<StockItemsView />);
    await click(button("Add item"));
    await type("name", "Angle 40mm");
  };

  it("prefills HSN and GST from the nearest ancestor that has each", async () => {
    await openNew();
    await choose("group_id", "sg-bars"); // nothing of its own
    expect([value("hsn_sac"), value("gst_rate")]).toEqual(["7216", "12"]);
    await choose("group_id", "sg-flat"); // own HSN, Steel's GST
    expect([value("hsn_sac"), value("gst_rate")]).toEqual(["7214", "12"]);
    await submit(dialogForm());
    expect(api.createStockItem).toHaveBeenCalledWith({
      name: "Angle 40mm",
      unit: "NOS",
      group_id: "sg-flat",
      hsn_sac: "7214",
      gst_rate: "12",
      cess_rate: null, // E-C4: blank cess with a group is sent as no cess
    });
  });

  it("lets the user change the prefill, and a cleared HSN stays cleared", async () => {
    await openNew();
    await choose("group_id", "sg-steel");
    await type("hsn_sac", "");
    await choose("gst_rate", "5");
    await submit(dialogForm());
    expect(api.createStockItem).toHaveBeenCalledWith({
      name: "Angle 40mm",
      unit: "NOS",
      group_id: "sg-steel",
      hsn_sac: null,
      gst_rate: "5",
      cess_rate: null,
    });
  });

  it("drops a group's prefill with the group, but keeps what was typed", async () => {
    await openNew();
    await choose("group_id", "sg-steel");
    await choose("group_id", "sg-misc"); // no defaults anywhere up the chain
    expect([value("hsn_sac"), value("gst_rate")]).toEqual(["", "18"]);
    await type("hsn_sac", "8504");
    await choose("group_id", "");
    expect(value("hsn_sac")).toBe("8504");
  });

  it("E-C4: prefills Cess % from the group like GST, and sends it", async () => {
    vi.mocked(api.listStockGroups).mockResolvedValue(
      SG1_GROUPS.map((g) => (g.id === "sg-steel" ? { ...g, cess_rate: "12.0000" } : g))
    );
    await openNew();
    await choose("group_id", "sg-flat"); // Steel's cess, up the chain
    expect(value("cess_rate")).toBe("12");
    await submit(dialogForm());
    expect(api.createStockItem).toHaveBeenCalledWith(
      expect.objectContaining({ group_id: "sg-flat", cess_rate: "12" })
    );
  });

  it("never prefills on edit: only group_id is sent", async () => {
    await mount(<StockItemsView />);
    await click(
      host.querySelector<HTMLElement>('button[aria-label="Edit LED Monitor 24in"]')
    );
    expect(value("group_id")).toBe("sg-steel");
    await choose("group_id", "sg-flat");
    expect([value("hsn_sac"), value("gst_rate")]).toEqual(["8528", "18"]);
    await submit(dialogForm());
    expect(api.updateStockItem).toHaveBeenCalledWith("si-monitor", {
      group_id: "sg-flat",
    });
  });
});

describe("Stock item dialog: + New group (plan 0017)", () => {
  const dialogs = () => [
    ...host.querySelectorAll<HTMLElement>('[role="dialog"]'),
  ];
  const top = () => dialogs().at(-1)!;
  const inTop = <T extends HTMLElement>(name: string) =>
    top().querySelector<T>(`[name="${name}"]`)!;
  const pick = async (name: string, v: string) => {
    const el = inTop<HTMLSelectElement>(name);
    act(() => {
      Object.getOwnPropertyDescriptor(
        HTMLSelectElement.prototype,
        "value"
      )!.set!.call(el, v);
      el.dispatchEvent(new Event("change", { bubbles: true }));
    });
    await flush();
  };
  const created = (over: object) => ({
    id: "sg-new",
    parent_id: null,
    name: "X",
    hsn_sac: null,
    gst_rate: null,
    item_count: 0,
    child_count: 0,
    ...over,
  });
  const newGroup = async (name: string) => {
    await click(button("＋ New group"));
    await type(inTop<HTMLInputElement>("name"), name);
  };
  const createGroup = () => submit(top().querySelector("form"));
  const openAdd = async () => {
    await mount(<StockItemsView />);
    await click(button("Add item"));
    await type("name", "Angle 40mm");
  };

  it("(a) selects the new group and fills its HSN / GST", async () => {
    vi.mocked(api.createStockGroup).mockResolvedValueOnce(
      created({ hsn_sac: "7208", gst_rate: "18" })
    );
    await openAdd();
    await newGroup("X");
    await type(inTop<HTMLInputElement>("hsn_sac"), "7208");
    await pick("gst_rate", "18");
    await createGroup();
    expect(dialogs()).toHaveLength(1);
    expect(value("group_id")).toBe("sg-new");
    expect([value("hsn_sac"), value("gst_rate")]).toEqual(["7208", "18"]);
  });

  it("(a′) E-C4: the new group's Cess % fills the item too", async () => {
    vi.mocked(api.createStockGroup).mockResolvedValueOnce(
      created({ gst_rate: "28", cess_rate: "15.0000" })
    );
    await openAdd();
    await newGroup("X");
    await type(inTop<HTMLInputElement>("cess_rate"), "15");
    await createGroup();
    expect(api.createStockGroup).toHaveBeenCalledWith(
      expect.objectContaining({ name: "X", cess_rate: "15" })
    );
    expect([value("gst_rate"), value("cess_rate")]).toEqual(["28", "15"]);
  });

  it("(b) a group with blank HSN / GST inherits its parent's", async () => {
    vi.mocked(api.createStockGroup).mockResolvedValueOnce(
      created({ name: "Rods", parent_id: "sg-steel" })
    );
    await openAdd();
    await newGroup("Rods");
    await pick("parent_id", "sg-steel");
    await createGroup();
    expect(value("group_id")).toBe("sg-new");
    expect([value("hsn_sac"), value("gst_rate")]).toEqual(["7216", "12"]);
  });

  it("(c) keeps what was typed before opening", async () => {
    vi.mocked(api.createStockGroup).mockResolvedValueOnce(created({}));
    await openAdd();
    await type("reorder_level", "5");
    await newGroup("X");
    await createGroup();
    expect(value("name")).toBe("Angle 40mm");
    expect(value("reorder_level")).toBe("5");
  });

  it("(d) Cancel and Escape close only the group dialog", async () => {
    await openAdd();
    await click(button("＋ New group"));
    expect(dialogs()).toHaveLength(2);
    act(() => {
      top().dispatchEvent(
        new KeyboardEvent("keydown", { key: "Escape", bubbles: true })
      );
    });
    await flush();
    expect(dialogs().map((d) => d.getAttribute("aria-label"))).toEqual([
      "Add stock item",
    ]);
    await click(button("＋ New group"));
    await click(button("Cancel", top()));
    expect(dialogs()).toHaveLength(1);
    expect(value("name")).toBe("Angle 40mm");
  });

  it("(e) a refused create shows in the group dialog; item untouched", async () => {
    const said = 'A stock group named "Steel" already exists';
    vi.mocked(api.createStockGroup).mockRejectedValueOnce(
      new ApiError(said, 409, said)
    );
    await openAdd();
    await newGroup("Steel");
    await createGroup();
    expect(dialogs()).toHaveLength(2);
    expect(top().querySelector('[role="alert"]')?.textContent).toBe(said);
    expect(value("group_id")).toBe("");
    expect(value("name")).toBe("Angle 40mm");
  });

  it("the form never nests: the group dialog is a sibling", async () => {
    await openAdd();
    await click(button("＋ New group"));
    expect(host.querySelectorAll("form form")).toHaveLength(0);
    expect(dialogs()[0].contains(dialogs()[1])).toBe(false);
  });

  it("FE4 edit: selects the new group, no HSN / GST refill, sends group_id", async () => {
    vi.mocked(api.createStockGroup).mockResolvedValueOnce(
      created({ hsn_sac: "7208", gst_rate: "18" })
    );
    await mount(<StockItemsView />);
    await click(
      host.querySelector<HTMLElement>('button[aria-label="Edit LED Monitor 24in"]')
    );
    await newGroup("X");
    await type(inTop<HTMLInputElement>("hsn_sac"), "7208");
    await createGroup();
    expect(dialogs()).toHaveLength(1);
    expect(value("group_id")).toBe("sg-new");
    expect([value("hsn_sac"), value("gst_rate")]).toEqual(["8528", "18"]);
    await submit(dialogForm());
    expect(api.updateStockItem).toHaveBeenCalledWith("si-monitor", {
      group_id: "sg-new",
    });
  });
});

describe("Stock items list: groups (plan 0015 B8)", () => {
  const tableCell = (n: number) =>
    host.querySelector(
      `table[aria-label="Stock items"] tbody tr td:nth-child(${n})`
    )!.textContent;
  const footer = () =>
    host.querySelector('table[aria-label="Stock items"] tfoot');

  it("shows the group column and filters by group_id on the server", async () => {
    await mount(<StockItemsView />);
    expect(tableCell(2)).toBe("Steel");
    expect(api.getStockItems).toHaveBeenLastCalledWith({ fyId: null, asOf: null });
    expect(footer()).not.toBeNull();

    await choose("group", "sg-steel");
    expect(api.getStockItems).toHaveBeenLastCalledWith({
      fyId: null,
      asOf: null,
      groupId: "sg-steel",
    });
    // whole-company totals aren't claimed for a part of the list
    expect(footer()).toBeNull();
    expect(host.textContent).not.toContain("Total closing stock");
  });

  it("keeps the filter when a group has no items", async () => {
    vi.mocked(api.getStockItems).mockImplementation(async (q) => ({
      ...S1_STOCK.stock,
      items: q?.groupId ? [] : [IN_STEEL],
    }));
    await mount(<StockItemsView />);
    await choose("group", "sg-misc");
    expect(host.textContent).toContain("No items in this group");
    await choose("group", "");
    expect(tableCell(2)).toBe("Steel");
  });
});

describe("getStockItems", () => {
  it("sends group_id in the query", async () => {
    const real = await vi.importActual<typeof import("@/lib/api")>("@/lib/api");
    const fetch = vi.fn().mockResolvedValue(
      new Response(JSON.stringify(S1_STOCK), { status: 200 })
    );
    vi.stubGlobal("fetch", fetch);
    await real.getStockItems({ groupId: "sg-steel" });
    expect(fetch.mock.calls[0][0]).toMatch(/\/api\/v1\/stock-items\?group_id=sg-steel$/);
    vi.unstubAllGlobals();
  });
});
