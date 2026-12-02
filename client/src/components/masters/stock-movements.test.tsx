import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import * as api from "@/lib/api";
import { ApiError } from "@/lib/api/errors";
import { FY_OPEN } from "@/test/fixtures/company";
import { S7_EMPTY, S7_MOVEMENTS } from "@/test/fixtures/stock";
import { host, mount, type, unmount } from "@/test/dom";

import { readMovementParams, StockMovementsView, type MovementParams } from "./stock-movements";

vi.mock("@/lib/api", async (original) => ({
  ...(await original<typeof import("@/lib/api")>()),
  getStockMovements: vi.fn(),
  listFinancialYears: vi.fn(),
}));
vi.mock("@/lib/auth/auth-context", () => ({
  useAuth: () => ({
    activeCompany: { id: "c1", name: "Sunrise Electronics", role: "auditor" },
    activeOrg: null,
  }),
}));

beforeEach(() => {
  vi.mocked(api.getStockMovements).mockReset().mockResolvedValue(S7_MOVEMENTS.movements);
  vi.mocked(api.listFinancialYears).mockReset().mockResolvedValue([FY_OPEN]);
});
afterEach(() => unmount());

const EMPTY: MovementParams = { fy: "", from: "", to: "" };
const rows = () =>
  [...host.querySelectorAll('table[aria-label="Movements"] tr')].map((r) => ({
    kind: r.getAttribute("data-row"),
    cells: [...r.querySelectorAll("td")].map((c) => c.textContent),
  }));

describe("Item movements (FE4)", () => {
  it("renders the S7 fixture: opening, rows (contra marked), closing", async () => {
    await mount(<StockMovementsView itemId="si-monitor" params={EMPTY} onChange={() => {}} />);
    expect(api.getStockMovements).toHaveBeenCalledWith("si-monitor", { fyId: null, from: null, to: null });
    const r = rows().filter((x) => x.kind);
    expect(r.map((x) => x.kind)).toEqual(["opening", "entry", "entry", "entry", "contra", "closing"]);
    expect(r[0].cells.slice(1)).toEqual(["Opening stock", "10"]);
    expect(r[1].cells.slice(1)).toEqual(["P0001Purchase", "Bharat Components", "20", "—", "₹1,90,000.00", "30"]);
    expect(r[2].cells.slice(1)).toEqual(["S0001Sales", "Acme Traders", "—", "18", "₹2,16,000.00", "12"]);
    expect(r[3].cells[6]).toBe("-3");
    expect(r[4].cells.slice(1)).toEqual(["S0003SalesContra", "Acme Traders", "15", "—", "-₹1,80,000.00", "12"]);
    expect(r[5].cells[1]).toBe("12 NOS");
    expect(host.querySelector('a[href="/books/vouchers/v-p1"]')).not.toBeNull();
    expect(host.querySelector("h1")!.textContent).toBe("LED Monitor 24in");
  });

  it("brought forward when the range starts mid-year; empty range", async () => {
    vi.mocked(api.getStockMovements).mockResolvedValue({ ...S7_EMPTY, from: "2026-05-01" });
    await mount(<StockMovementsView itemId="si-monitor" params={EMPTY} onChange={() => {}} />);
    expect(host.textContent).toContain("Brought forward");
    expect(host.textContent).toContain("No movements in this range.");
  });

  it("shows the server's cap message", async () => {
    vi.mocked(api.getStockMovements).mockRejectedValue(
      new ApiError("x", 422, "Too many entries for one page; choose a shorter date range")
    );
    await mount(<StockMovementsView itemId="si-monitor" params={EMPTY} onChange={() => {}} />);
    expect(host.textContent).toContain("Too many entries for one page; choose a shorter date range");
  });

  it("dates go to the URL; params read back", async () => {
    const onChange = vi.fn();
    await mount(<StockMovementsView itemId="si-monitor" params={EMPTY} onChange={onChange} />);
    await type(host.querySelector<HTMLInputElement>('input[name="from"]')!, "2026-04-10");
    expect(onChange).toHaveBeenCalledWith({ fy: "", from: "2026-04-10", to: "" });
    expect(readMovementParams(new URLSearchParams("fy=fy-1&from=bad&to=2026-05-01"))).toEqual({
      fy: "fy-1",
      from: "",
      to: "2026-05-01",
    });
  });
});
