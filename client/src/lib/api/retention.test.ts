import { afterEach, describe, expect, it, vi } from "vitest";

import { canManageRetention } from "@/lib/auth/permissions";

import {
  confirmLowerOf,
  getOriginalUrl,
  patchCompanyRetention,
  patchOrgRetention,
  previewCompanyRetention,
} from "./retention";
import { retentionMock } from "./retention-mock";
import { ApiError } from "./errors";

const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
function mockFetch(status: number, body: unknown) {
  const f = vi.fn().mockResolvedValue(json(status, body));
  vi.stubGlobal("fetch", f);
  return f;
}
afterEach(() => {
  vi.unstubAllGlobals();
  vi.unstubAllEnvs();
  retentionMock.reset();
});

describe("getOriginalUrl (AC1)", () => {
  it("maps 200 to ok", async () => {
    const body = {
      url: "https://r2/x?sig",
      content_type: "application/pdf",
      filename: "a.pdf",
      byte_size: 10,
      expires_in: 300,
    };
    const f = mockFetch(200, body);
    await expect(getOriginalUrl("d 1")).resolves.toEqual({
      kind: "ok",
      ...body,
    });
    expect(String(f.mock.calls[0][0])).toContain("/documents/d%201/original");
  });

  it.each([
    [404, "no_original"],
    [410, "original_deleted"],
    [404, "not_available_here"],
    [503, "storage_unavailable"],
  ])("maps %i %s", async (status, code) => {
    mockFetch(status, { detail: { code, message: "msg" } });
    await expect(getOriginalUrl("d")).resolves.toMatchObject({
      kind: code,
      message: "msg",
    });
  });

  it("keeps the deleted_on date", async () => {
    mockFetch(410, {
      detail: { code: "original_deleted", message: "m", deleted_on: "2035-03-31" },
    });
    await expect(getOriginalUrl("d")).resolves.toMatchObject({
      deleted_on: "2035-03-31",
    });
  });

  it("throws for the plain-string 404", async () => {
    mockFetch(404, { detail: "Document not found" });
    await expect(getOriginalUrl("d")).rejects.toMatchObject({
      status: 404,
      message: "Document not found",
    });
  });
});

describe("getOriginalUrl link resolving (plan 0022 AC4)", () => {
  // API_BASE is read at module load, so re-import under the stubbed env.
  async function urlFor(url: string, proxy: string) {
    vi.stubEnv("NEXT_PUBLIC_API_PROXY", proxy);
    vi.stubEnv("NEXT_PUBLIC_API_URL", "http://localhost:8000");
    vi.resetModules();
    const { getOriginalUrl } = await import("./retention");
    mockFetch(200, { url });
    const r = await getOriginalUrl("d");
    return r.kind === "ok" ? r.url : r.kind;
  }

  it.each(["https://r2.example/x?sig=1", "http://localhost:9010/b/x?sig=1"])(
    "leaves the absolute url %s unchanged",
    async (url) => {
      await expect(urlFor(url, "")).resolves.toBe(url);
    }
  );

  it("keeps a root-relative url as is when API_BASE is empty (proxy)", async () => {
    await expect(urlFor("/api/v1/originals/x", "1")).resolves.toBe(
      "/api/v1/originals/x"
    );
  });

  it("prefixes API_BASE in direct mode", async () => {
    await expect(urlFor("/api/v1/originals/x", "")).resolves.toBe(
      "http://localhost:8000/api/v1/originals/x"
    );
  });
});

describe("retention writes", () => {
  it("sends years and confirm_eligible_count", async () => {
    const f = mockFetch(200, {});
    await patchCompanyRetention(8, 3);
    const [url, init] = f.mock.calls[0];
    expect(String(url)).toContain("/api/v1/company/retention");
    expect(init.method).toBe("PATCH");
    expect(JSON.parse(init.body)).toEqual({ years: 8, confirm_eligible_count: 3 });
  });
  it("omits the confirm when absent; null follows the org", async () => {
    const f = mockFetch(200, {});
    await patchCompanyRetention(null);
    expect(JSON.parse(f.mock.calls[0][1].body)).toEqual({ years: null });
  });
  it("hits the org paths", async () => {
    const f = mockFetch(200, {});
    await patchOrgRetention("o1", 10);
    expect(String(f.mock.calls[0][0])).toContain("/api/v1/orgs/o1/retention");
  });
  it("confirmLowerOf reads the 409 detail", async () => {
    const d = {
      code: "confirm_lower",
      eligible_count: 3,
      delete_not_before: "2026-12-22",
      message: "m",
    };
    mockFetch(409, { detail: d });
    const err = await patchCompanyRetention(8).catch((e) => e);
    expect(confirmLowerOf(err)).toEqual(d);
    expect(confirmLowerOf(new ApiError("x", 409, "other"))).toBeNull();
    expect(confirmLowerOf(new Error("x"))).toBeNull();
  });
});

describe("retention mock (dev)", () => {
  it("lowering needs the confirm; confirming applies it", async () => {
    await retentionMock.patchCompany(12);
    const p = await retentionMock.previewCompany(8);
    expect(p).toMatchObject({ lowering: true, eligible_count: 3, years_after: 8 });
    const err = await retentionMock.patchCompany(8).catch((e) => e);
    expect(confirmLowerOf(err)?.eligible_count).toBe(3);
    const wrong = await retentionMock.patchCompany(8, 2).catch((e) => e);
    expect(confirmLowerOf(wrong)).not.toBeNull();
    const done = await retentionMock.patchCompany(8, 3);
    expect(done).toMatchObject({ years: 8, inherited: false });
  });
  it("raising and no-ops save directly; invalid is 422", async () => {
    await expect(retentionMock.patchCompany(10)).resolves.toMatchObject({
      years: 10,
    });
    await expect(retentionMock.patchCompany(10)).resolves.toMatchObject({
      years: 10,
    });
    await expect(
      retentionMock.patchCompany(9 as never)
    ).rejects.toMatchObject({ status: 422 });
    await expect(retentionMock.patchOrg(12)).resolves.toMatchObject({ years: 12 });
  });
  it("preview via the api wrapper uses the mock outside tests only", async () => {
    mockFetch(200, { years_after: 8, lowering: false, eligible_count: 0, delete_not_before: "x" });
    await expect(previewCompanyRetention(8)).resolves.toMatchObject({
      years_after: 8,
    });
  });
});

describe("canManageRetention", () => {
  it.each([
    ["platform_admin", true],
    ["org_admin", true],
    ["business_owner", true],
    ["ca_professional", false],
    ["finance_manager", false],
    ["accountant", false],
    ["auditor", false],
    [null, false],
  ])("%s → %s", (role, ok) => {
    expect(canManageRetention({ role: role as never })).toBe(ok);
  });
  it("no org → false", () => {
    expect(canManageRetention(null)).toBe(false);
  });
});
