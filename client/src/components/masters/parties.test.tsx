import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import * as api from "@/lib/api";
import { ApiError } from "@/lib/api/errors";
import { partyInput, partyPatch, partyForm } from "@/lib/masters";
import { FY_OPEN } from "@/test/fixtures/company";
import { M2_ACME, M2_PARTIES, M2_STEEL } from "@/test/fixtures/masters";
import {
  $,
  button,
  choose,
  click,
  field,
  host,
  mount,
  submit,
  type,
  unmount,
} from "@/test/dom";

import { PartiesView } from "./parties";

vi.mock("@/lib/api", async (original) => ({
  ...(await original<typeof import("@/lib/api")>()),
  listParties: vi.fn(),
  listFinancialYears: vi.fn(),
  createParty: vi.fn(),
  updateParty: vi.fn(),
  deleteParty: vi.fn(),
}));
const auth = vi.hoisted(() => ({ role: "accountant" as string | null }));
vi.mock("@/lib/auth/auth-context", () => ({
  useAuth: () => ({
    activeCompany: { id: "c1", name: "Sunrise Enterprise", role: auth.role },
    activeOrg: null,
  }),
}));
const router = vi.hoisted(() => ({ push: vi.fn() }));
vi.mock("next/navigation", () => ({ useRouter: () => router }));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

beforeEach(() => {
  auth.role = "accountant";
  router.push.mockReset();
  vi.mocked(api.listParties).mockReset().mockResolvedValue(M2_PARTIES.parties);
  vi.mocked(api.listFinancialYears).mockReset().mockResolvedValue([FY_OPEN]);
  vi.mocked(api.createParty).mockReset();
  vi.mocked(api.updateParty).mockReset();
  vi.mocked(api.deleteParty).mockReset();
});
afterEach(() => unmount());

const rows = (table: string) =>
  [...host.querySelectorAll(`table[aria-label="${table}"] tbody tr`)].map((r) =>
    [...r.querySelectorAll("td")]
      .slice(0, 5)
      .map((c) => c.textContent)
  );
const row = (id: string) => host.querySelector<HTMLElement>(`tr[data-party="${id}"]`)!;
const dialog = () => host.querySelector<HTMLElement>('[role="dialog"]');
const dialogForm = () => dialog()!.querySelector("form");

describe("Parties (FE4)", () => {
  it("lists customers and suppliers with the server's balance and position", async () => {
    await mount(<PartiesView />);
    expect(rows("Customers")).toEqual([
      ["Acme Traders", "—", "Karnataka (29)", "₹10,000.00 Dr", "Owes us"],
      ["Beta Retail", "—", "Karnataka (29)", "₹2,000.00 Cr", "Advance received"],
    ]);
    expect(rows("Suppliers")).toEqual([
      ["New Vendor", "—", "—", "Nil", "Settled"],
      ["Steel Supplies", "27AAAAA0000A1Z5", "Maharashtra (27)", "₹11,800.00 Cr", "We owe them"],
    ]);
  });

  it("opens a party's ledger statement", async () => {
    await mount(<PartiesView />);
    await click(row("p-steel"));
    expect(router.push).toHaveBeenCalledWith("/masters/ledger?ledger=l-steel&fy=fy-1");
  });

  it.each(["data_entry_operator", "auditor"])("is read-only for %s", async (role) => {
    auth.role = role;
    await mount(<PartiesView />);
    expect(rows("Customers")).toHaveLength(2);
    expect(button("New party")).toBeUndefined();
    expect(button("Edit")).toBeUndefined();
    expect(button("Delete")).toBeUndefined();
  });

  it("offers Delete only while the server says can_delete", async () => {
    await mount(<PartiesView />);
    expect(button("Delete", row("p-new"))).toBeDefined();
    expect(button("Delete", row("p-acme"))).toBeUndefined();
    expect(button("Edit", row("p-acme"))).toBeDefined();
  });

  it("labels the Name input for screen readers", async () => {
    await mount(<PartiesView />);
    await click(button("New party"));
    const input = dialog()!.querySelector<HTMLInputElement>('input[name="name"]')!;
    expect([...input.labels!].map((l) => l.textContent)).toEqual(["Name"]);
  });

  it("adds a supplier with a GSTIN: State fills and locks, is not sent", async () => {
    vi.mocked(api.createParty).mockResolvedValue(M2_STEEL);
    await mount(<PartiesView />);
    await click(button("New party"));
    await choose("party_type", "supplier");
    await type("name", " Steel Supplies ");
    await type("gstin", "27aaaaa0000a1z5");
    const state = field<HTMLSelectElement>("state_code");
    expect(state.value).toBe("27");
    expect(state.disabled).toBe(true);
    await submit(dialogForm());
    expect(api.createParty).toHaveBeenCalledWith({
      party_type: "supplier",
      name: "Steel Supplies",
      gstin: "27AAAAA0000A1Z5",
    });
    expect(dialog()).toBeNull();
  });

  it("E-C4: a supplier can be marked usually under reverse charge; a customer has no such box", async () => {
    vi.mocked(api.createParty).mockResolvedValue(M2_STEEL);
    await mount(<PartiesView />);
    await click(button("New party"));
    expect(field("reverse_charge_default")).toBeNull();
    await choose("party_type", "supplier");
    expect(dialog()!.textContent).toContain(
      "Usually under reverse charge (e.g. GTA, legal services)"
    );
    await type("name", "Fast Freight GTA");
    await choose("state_code", "29");
    await click(field<HTMLInputElement>("reverse_charge_default"));
    await submit(dialogForm());
    expect(api.createParty).toHaveBeenCalledWith(
      expect.objectContaining({ party_type: "supplier", reverse_charge_default: true })
    );
  });

  it("shows the 409 (GSTIN taken) in the dialog", async () => {
    const msg = "GSTIN 27AAAAA0000A1Z5 is already used by 'Steel Supplies'";
    vi.mocked(api.createParty).mockRejectedValue(new ApiError(msg, 409, msg));
    await mount(<PartiesView />);
    await click(button("New party"));
    await type("name", "Steel Two");
    await type("gstin", "27AAAAA0000A1Z5");
    await submit(dialogForm());
    expect(dialog()!.textContent).toContain(msg);
  });

  it("edits only what changed and keeps a 422 detail inline", async () => {
    const msg = "PIN code must be 6 digits";
    vi.mocked(api.updateParty).mockRejectedValueOnce(new ApiError(msg, 422, msg));
    await mount(<PartiesView />);
    await click(button("Edit", row("p-acme")));
    expect(dialog()!.textContent).toContain(
      "Changes apply to new entries; posted vouchers keep their details"
    );
    expect(field<HTMLInputElement>("name").value).toBe("Acme Traders");
    await type("pincode", "5600");
    await submit(dialogForm());
    expect(api.updateParty).toHaveBeenCalledWith("p-acme", { pincode: "5600" });
    expect(dialog()!.textContent).toContain(msg);
  });

  it("E-C4: editing a supplier sends only the changed reverse-charge default", async () => {
    vi.mocked(api.updateParty).mockResolvedValue(M2_STEEL);
    await mount(<PartiesView />);
    await click(button("Edit", row("p-acme")));
    expect(field("reverse_charge_default")).toBeNull(); // a customer
    await submit(dialogForm());
    await click(button("Edit", row("p-steel")));
    await click(field<HTMLInputElement>("reverse_charge_default"));
    await submit(dialogForm());
    expect(api.updateParty).toHaveBeenCalledWith("p-steel", { reverse_charge_default: true });
  });

  it("closes without a call when nothing changed", async () => {
    await mount(<PartiesView />);
    await click(button("Edit", row("p-acme")));
    await submit(dialogForm());
    expect(api.updateParty).not.toHaveBeenCalled();
    expect(dialog()).toBeNull();
  });

  it("deletes an unused party after confirming", async () => {
    vi.mocked(api.deleteParty).mockResolvedValue(undefined);
    await mount(<PartiesView />);
    await click(button("Delete", row("p-new")));
    await submit(dialogForm());
    expect(api.deleteParty).toHaveBeenCalledWith("p-new");
    expect(dialog()).toBeNull();
    expect($("table")).not.toBeNull();
  });
});

describe("party form → M5/M6 bodies", () => {
  it("M5 leaves blanks out and sends state only without a GSTIN", () => {
    expect(
      partyInput("customer", {
        ...partyForm(M2_ACME),
        name: "Acme",
        registration_type: "",
      })
    ).toEqual({ party_type: "customer", name: "Acme", state_code: "29" });
  });

  it("M6 sends a cleared GSTIN as '' and the newly picked state", () => {
    const form = { ...partyForm(M2_STEEL), gstin: "", state_code: "29" };
    expect(partyPatch(M2_STEEL, form)).toEqual({ gstin: "", state_code: "29" });
  });

  it("M6 normalises a GSTIN with spaces before comparing", () => {
    const form = { ...partyForm(M2_STEEL), gstin: " 27aaaaa 0000a1z5 " };
    expect(partyPatch(M2_STEEL, form)).toEqual({});
  });
});
