import { afterEach, describe, expect, it, vi } from "vitest";

import * as api from "@/lib/api";
import { ApiError } from "@/lib/api/errors";

import {
  availableActions,
  headsTotal,
  isNoReconRun,
  linesTotals,
  readReconParams,
  reconRefusal,
  validateUpload,
} from "./gst-recon";

const xlsx = new File(["x"], "GSTR-2A.xlsx");
const draft = { file: xlsx, period: "2026-05", tolerance: "", dateWindowDays: "" };

describe("upload validation (D-C6)", () => {
  it("accepts a file, a period and no options", () => {
    expect(validateUpload(draft)).toEqual({});
  });
  it("needs a period and an .xlsx file", () => {
    expect(validateUpload({ ...draft, period: "" }).period).toBeTruthy();
    expect(validateUpload({ ...draft, file: null }).file).toBeTruthy();
    expect(validateUpload({ ...draft, file: new File(["x"], "a.csv") }).file).toMatch(/\.xlsx/);
    expect(validateUpload({ ...draft, file: new File(["x"], "A.XLSX") })).toEqual({});
  });
  it("tolerance is 0–100 with at most two decimals", () => {
    for (const ok of ["0", "1", "100", "100.00", "2.5"])
      expect(validateUpload({ ...draft, tolerance: ok }).tolerance, ok).toBeUndefined();
    for (const bad of ["-1", "100.01", "abc", "1.234", "1e2"])
      expect(validateUpload({ ...draft, tolerance: bad }).tolerance, bad).toBeTruthy();
  });
  it("date window is whole days 0–31", () => {
    for (const ok of ["0", "7", "31"])
      expect(validateUpload({ ...draft, dateWindowDays: ok }).dateWindowDays, ok).toBeUndefined();
    for (const bad of ["32", "-1", "1.5", "x"])
      expect(validateUpload({ ...draft, dateWindowDays: bad }).dateWindowDays, bad).toBeTruthy();
  });
});

describe("recon API payloads", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("builds the multipart body: file, period, gstr2a, optional options", () => {
    const fd = api.reconUploadForm({ file: xlsx, period: "2026-05" });
    expect([...fd.keys()].sort()).toEqual(["file", "period", "source_kind"]);
    expect(fd.get("source_kind")).toBe("gstr2a");
    expect((fd.get("file") as File).name).toBe("GSTR-2A.xlsx");
    const full = api.reconUploadForm({
      file: xlsx,
      period: "2026-27-Q1",
      tolerance: " 2.50 ",
      dateWindowDays: "10",
    });
    expect(full.get("tolerance")).toBe("2.50");
    expect(full.get("date_window_days")).toBe("10");
    expect(full.get("period")).toBe("2026-27-Q1");
  });

  it("POSTs it as FormData with no JSON content type", async () => {
    const fetch = vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ run: { id: "r1" } }), { status: 201 })
    );
    vi.stubGlobal("fetch", fetch);
    const run = await api.createReconRun({ file: xlsx, period: "2026-05" });
    expect(run.id).toBe("r1");
    const [url, init] = fetch.mock.calls[0];
    expect(String(url).replace(/^https?:\/\/[^/]+/, "")).toBe("/api/v1/gst/recon/runs");
    expect(init.method).toBe("POST");
    expect(init.body).toBeInstanceOf(FormData);
    expect(init.headers).toBeUndefined();
  });

  it("builds the run detail query from outcome, flag, q and the page", () => {
    expect(api.reconDetailQuery()).toBe("");
    expect(
      api.reconDetailQuery({ outcome: "suggested", flag: "rate_derived", q: " MI ", page: 3, pageSize: 50 })
    ).toBe("?outcome=suggested&flag=rate_derived&q=MI&page=3&page_size=50");
    expect(api.reconDetailQuery({ page: 1 })).toBe("");
  });

  it("calls the runs, detail, action, export and 3B-basis routes", async () => {
    const fetch = vi.fn().mockImplementation(async () => new Response("{}", { status: 200 }));
    vi.stubGlobal("fetch", fetch);
    await api.listReconRuns("2026-05");
    await api.getReconRun("r 1", { outcome: "matched" });
    await api.postReconAction("r1", "x1", { action: "resolve", note: "ok" });
    await api.getGstr3b("2026-05", "reconciliation");
    const urls = fetch.mock.calls.map((c) => String(c[0]).replace(/^https?:\/\/[^/]+/, ""));
    expect(urls).toEqual([
      "/api/v1/gst/recon/runs?period=2026-05",
      "/api/v1/gst/recon/runs/r%201?outcome=matched",
      "/api/v1/gst/recon/runs/r1/results/x1/actions",
      "/api/v1/gst/gstr3b?period=2026-05&itc_basis=reconciliation",
    ]);
    expect(JSON.parse(fetch.mock.calls[2][1].body)).toEqual({ action: "resolve", note: "ok" });
    expect(api.reconRunXlsxUrl("r1")).toMatch(/\/api\/v1\/gst\/recon\/runs\/r1\.xlsx$/);
  });
});

describe("actions by outcome (D-C6)", () => {
  const acts = (outcome: api.ReconOutcome, state = "open") =>
    availableActions({ outcome, state });
  it("matched offers nothing", () => expect(acts("matched")).toEqual([]));
  it("suggested: accept/reject, resolve, ignore — no link", () =>
    expect(acts("suggested")).toEqual(["accept", "reject", "resolve", "ignore"]));
  it("the two missing outcomes can link; mismatch cannot", () => {
    expect(acts("missing_in_portal")).toEqual(["link", "resolve", "ignore"]);
    expect(acts("missing_in_books")).toEqual(["link", "resolve", "ignore"]);
    expect(acts("amount_mismatch")).toEqual(["resolve", "ignore"]);
  });
  it("leaves out the action the result already stands on", () => {
    expect(acts("suggested", "accept")).toEqual(["reject", "resolve", "ignore"]);
    expect(acts("amount_mismatch", "ignore")).toEqual(["resolve"]);
  });
});

describe("helpers", () => {
  it("reads URL params defensively", () => {
    const p = readReconParams(
      new URLSearchParams("fy=f1&period=2026-05&run=r1&outcome=suggested&flag=x&q=mi&page=3")
    );
    expect(p).toEqual({ fy: "f1", period: "2026-05", run: "r1", outcome: "suggested", flag: "x", q: "mi", page: 3 });
    const bad = readReconParams(new URLSearchParams("period=May&outcome=nope&page=-2"));
    expect(bad).toMatchObject({ period: "", outcome: "", page: 1 });
  });
  it("sums heads and lines exactly", () => {
    expect(headsTotal({ igst: "0.10", cgst: "0.20", sgst: "0.30", cess: "0.00" })).toBe("0.60");
    expect(headsTotal(undefined)).toBeNull();
    expect(
      linesTotals([
        { taxable: "100.10", igst: "0.00", cgst: "9.00", sgst: "9.00", cess: "0.00" },
        { taxable: "50.20", igst: "0.00", cgst: "1.25", sgst: "1.25", cess: "0.00" },
      ])
    ).toEqual({ taxable: "150.30", igst: "0.00", cgst: "10.25", sgst: "10.25", cess: "0.00" });
    expect(linesTotals([])).toBeNull();
  });
  it("shows the server's text for 404/409/422 and nothing for other errors", () => {
    expect(reconRefusal(new ApiError("generic", 422, "No readable document in the file"))).toBe(
      "No readable document in the file"
    );
    expect(reconRefusal(new ApiError("Wrong action", 409, "Wrong action"))).toBe("Wrong action");
    expect(reconRefusal(new ApiError("boom", 500))).toBeNull();
    expect(isNoReconRun(new ApiError("x", 409))).toBe(true);
    expect(isNoReconRun(new ApiError("x", 404))).toBe(false);
  });
});
