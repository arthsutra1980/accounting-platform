import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import * as api from "@/lib/api";
import { ApiError } from "@/lib/api/errors";
import { FY_NEXT, FY_OPEN } from "@/test/fixtures/company";
import { $, button, choose, click, host, mount, type, unmount } from "@/test/dom";

import {
  readAsOfParams,
  readRangeParams,
  reportSearch,
  type RangeParams,
} from "./params";
import { ReportShell } from "./report-shell";

vi.mock("@/lib/api", async (original) => ({
  ...(await original<typeof import("@/lib/api")>()),
  listFinancialYears: vi.fn(),
}));
const auth = vi.hoisted(() => ({
  company: null as null | { id: string; name: string; role: string },
}));
vi.mock("@/lib/auth/auth-context", () => ({
  useAuth: () => ({ activeCompany: auth.company, activeOrg: null }),
}));
vi.mock("@/lib/auth/use-can", () => ({ useCan: () => true }));

const load = vi.fn();
const onCsv = vi.fn();
const seen: RangeParams[] = [];

function Harness({ initial }: { initial?: Partial<RangeParams> }) {
  const [params, setParams] = useState<RangeParams>({
    fy: "",
    from: "",
    to: "",
    ...initial,
  });
  const report = useQuery({
    queryKey: ["r", params],
    queryFn: () => load(params),
  });
  return (
    <ReportShell
      title="Test report"
      what="the test report"
      params={params}
      onChange={(next) => {
        seen.push(next);
        setParams(next);
      }}
      dates={[
        { key: "from", label: "From" },
        { key: "to", label: "To" },
      ]}
      report={report}
      onCsv={onCsv}
    >
      {(data: { fy_id: string; from: string; to: string }) => (
        <p data-testid="body">body {data.fy_id}</p>
      )}
    </ReportShell>
  );
}

const DATA = { fy_id: "fy-1", from: "2026-04-01", to: "2027-03-31" };
const refuse = (status: number, detail: unknown) =>
  load.mockRejectedValue(new ApiError("generic message", status, detail));

beforeEach(() => {
  auth.company = { id: "c1", name: "Sunrise Enterprise", role: "auditor" };
  seen.length = 0;
  load.mockReset().mockResolvedValue(DATA);
  onCsv.mockReset();
  vi.mocked(api.listFinancialYears)
    .mockReset()
    .mockResolvedValue([FY_OPEN, FY_NEXT]);
});
afterEach(() => unmount());

describe("report params", () => {
  it("round-trips through the URL, leaving unset ones out", () => {
    const range = { fy: "fy-1", from: "2026-11-01", to: "" };
    expect(reportSearch(range)).toBe("fy=fy-1&from=2026-11-01");
    expect(readRangeParams(new URLSearchParams(reportSearch(range)))).toEqual(
      range
    );
    const asOf = { fy: "", as_of: "2027-03-31" };
    expect(reportSearch(asOf)).toBe("as_of=2027-03-31");
    expect(readAsOfParams(new URLSearchParams(reportSearch(asOf)))).toEqual(
      asOf
    );
    expect(readRangeParams(new URLSearchParams("from=nonsense&to=1")))
      .toEqual({ fy: "", from: "", to: "" });
    // shaped but impossible: sent on, so the server's 422 explains it
    expect(readAsOfParams(new URLSearchParams("as_of=2026-02-30")).as_of).toBe(
      "2026-02-30"
    );
  });
});

describe("ReportShell", () => {
  const input = (name: string) => $<HTMLInputElement>(`[name="${name}"]`)!;

  it("shows the resolved year and dates, and changing them updates params", async () => {
    await mount(<Harness />);
    expect(host.textContent).toContain("body fy-1");
    expect(input("from").value).toBe("2026-04-01");
    expect(input("to").value).toBe("2027-03-31");
    expect($<HTMLSelectElement>('[name="fy"]')!.value).toBe("fy-1");

    await type("from", "2026-11-01");
    expect(seen.at(-1)).toEqual({ fy: "", from: "2026-11-01", to: "" });
    await choose("fy", FY_NEXT.id);
    expect(seen.at(-1)).toEqual({ fy: FY_NEXT.id, from: "", to: "" });
    await click(button("Clear"));
    expect(seen.at(-1)).toEqual({ fy: FY_NEXT.id, from: "", to: "" });
  });

  it("prints, and exports the loaded report", async () => {
    const print = vi.fn();
    vi.stubGlobal("print", print);
    await mount(<Harness />);
    await click(button("Print"));
    expect(print).toHaveBeenCalled();
    await click(button("Excel/CSV"));
    expect(onCsv).toHaveBeenCalledWith(DATA);
    expect($("[data-print-scope]")!.textContent).toBe(
      "Sunrise Enterprise · FY 2026-27 · 1-Apr-2026 to 31-Mar-2027"
    );
    vi.unstubAllGlobals();
  });

  it("shows a 422 refusal verbatim and disables Print / CSV", async () => {
    refuse(422, "from must be on or before to");
    await mount(<Harness />);
    expect(host.textContent).toContain("Can't show the test report");
    expect(host.textContent).toContain("from must be on or before to");
    expect(button("Print")!.disabled).toBe(true);
    expect(button("Excel/CSV")!.disabled).toBe(true);
  });

  it("404 offers the current year", async () => {
    refuse(404, "Financial year not found");
    await mount(<Harness initial={{ fy: "gone", from: "2026-05-01" }} />);
    expect(host.textContent).toContain("Financial year not found");
    load.mockResolvedValue(DATA);
    await click(button("Show the current year"));
    expect(seen.at(-1)).toEqual({ fy: "", from: "", to: "" });
    expect(host.textContent).toContain("body fy-1");
  });

  it("no company, no year, and a failed load each say so", async () => {
    auth.company = null;
    await mount(<Harness />);
    expect(host.textContent).toContain("Select a company");

    auth.company = { id: "c1", name: "S", role: "auditor" };
    vi.mocked(api.listFinancialYears).mockResolvedValue([]);
    refuse(409, "no financial year");
    await mount(<Harness />);
    expect(host.textContent).toContain("This company has no financial year");

    vi.mocked(api.listFinancialYears).mockResolvedValue([FY_OPEN]);
    refuse(500, undefined);
    await mount(<Harness />);
    expect(host.textContent).toContain("Couldn't load the test report");
  });

  it("shows a skeleton while loading", async () => {
    load.mockReturnValue(new Promise(() => {}));
    await mount(<Harness />);
    expect(host.textContent).not.toContain("body");
    expect(button("Print")!.disabled).toBe(true);
  });
});
