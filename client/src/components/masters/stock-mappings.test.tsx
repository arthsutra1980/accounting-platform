import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import * as api from "@/lib/api";
import { ApiError } from "@/lib/api/errors";
import { FY_OPEN, K1_COMPANY } from "@/test/fixtures/company";
import { S1_MONITOR, S1_STOCK } from "@/test/fixtures/stock";
import { T5_PARTY_NOT_STOCK, T5_ROW } from "@/test/fixtures/stock-inbox";
import { $, button, choose, click, field, host, mount, unmount } from "@/test/dom";

import { StockItemsView } from "./stock-items";

vi.mock("@/lib/api", async (original) => ({
  ...(await original<typeof import("@/lib/api")>()),
  getStockItems: vi.fn(),
  listStockGroups: vi.fn(),
  getCompany: vi.fn(),
  listFinancialYears: vi.fn(),
  getStockMappings: vi.fn(),
  deleteStockMapping: vi.fn(),
}));
const auth = vi.hoisted(() => ({ role: "finance_manager" as string | null }));
vi.mock("@/lib/auth/auth-context", () => ({
  useAuth: () => ({
    activeCompany: { id: "c1", name: "Sunrise Electronics", role: auth.role },
    activeOrg: null,
  }),
}));
vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }) }));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

beforeEach(() => {
  vi.mocked(api.listStockGroups).mockReset().mockResolvedValue([]);
  auth.role = "finance_manager";
  vi.mocked(api.getStockItems).mockReset().mockResolvedValue(S1_STOCK.stock);
  vi.mocked(api.getCompany).mockReset().mockResolvedValue(K1_COMPANY);
  vi.mocked(api.listFinancialYears).mockReset().mockResolvedValue([FY_OPEN]);
  vi.mocked(api.getStockMappings)
    .mockReset()
    .mockResolvedValue([T5_ROW, T5_PARTY_NOT_STOCK]);
  vi.mocked(api.deleteStockMapping).mockReset().mockResolvedValue(undefined);
});
afterEach(() => unmount());

const rows = () => [...host.querySelectorAll("[data-mapping]")];

describe("Mappings list on the Stock page (T5)", () => {
  it("lists description, scope, target and who changed it", async () => {
    await mount(<StockItemsView />);
    expect(rows()).toHaveLength(2);
    const [a, b] = rows().map((r) => r.textContent);
    expect(a).toContain("angle iron 40mm");
    expect(a).toContain("All parties");
    expect(a).toContain("MS Angle 40x40");
    expect(a).toContain("Ravi · 2 Dec 2026");
    expect(b).toContain("service charges");
    expect(b).toContain("Bharat Steel");
    expect(b).toContain("Not stock");
    expect(api.getStockMappings).toHaveBeenCalledWith({
      stockItemId: null,
      notStock: false,
    });
  });

  it("filters by item and by not-stock (server-side)", async () => {
    await mount(<StockItemsView />);
    await choose("mapping_item", S1_MONITOR.id);
    expect(api.getStockMappings).toHaveBeenLastCalledWith({
      stockItemId: S1_MONITOR.id,
      notStock: false,
    });
    await click(field("mapping_not_stock"));
    expect(api.getStockMappings).toHaveBeenLastCalledWith({
      stockItemId: null,
      notStock: true,
    });
    expect(field<HTMLSelectElement>("mapping_item").disabled).toBe(true);
  });

  it("says so when there are none, or none match", async () => {
    vi.mocked(api.getStockMappings).mockResolvedValue([]);
    await mount(<StockItemsView />);
    expect(host.textContent).toContain("No mappings yet");
    await click(field("mapping_not_stock"));
    expect(host.textContent).toContain("No mappings match");
  });

  it("Forget (masters:write) asks first, calls T4 and shows a refusal inline", async () => {
    await mount(<StockItemsView />);
    await click(button("Forget", rows()[0]));
    expect(api.deleteStockMapping).not.toHaveBeenCalled();
    expect(rows()[0].textContent).toContain("Forget for");
    await click(button("Forget", rows()[0]));
    expect(api.deleteStockMapping).toHaveBeenCalledWith("map-1");
    vi.mocked(api.deleteStockMapping).mockRejectedValue(
      new ApiError("x", 403, "Only an accountant can change an existing mapping")
    );
    await click(button("Forget", rows()[1]));
    await click(button("Forget", rows()[1]));
    expect(host.textContent).toContain("Only an accountant can change an existing mapping");
  });

  it("no Forget for a role without masters:write (still lists)", async () => {
    auth.role = "data_entry_operator";
    await mount(<StockItemsView />);
    expect(rows()).toHaveLength(2);
    expect(rows()[0].querySelector("button")).toBeNull();
    expect($('[aria-label="Stock mappings"]')).not.toBeNull();
  });

  it("is not shown when stock is off", async () => {
    vi.mocked(api.getCompany).mockResolvedValue({
      ...K1_COMPANY,
      company: { ...K1_COMPANY.company, stock_enabled: false },
    });
    await mount(<StockItemsView />);
    expect(api.getStockMappings).not.toHaveBeenCalled();
    expect(host.textContent).not.toContain("Mappings");
  });
});
