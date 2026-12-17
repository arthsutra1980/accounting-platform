/** Plan 0023 FE-A1: the admin client's wire calls and the suspension redirect. */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import * as admin from "./admin";
import { getMe } from "./auth";
import { apiFetch } from "./client";
import { ApiError } from "./errors";
import { suspensionLoginUrl } from "./suspension";

const fetchMock = vi.fn();
const assign = vi.fn();
const answer = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status });

beforeEach(() => {
  vi.stubEnv("NEXT_PUBLIC_AUTH_MOCK", "0");
  vi.stubGlobal("fetch", fetchMock);
  vi.stubGlobal("location", { assign });
  vi.spyOn(console, "error").mockImplementation(() => {});
  fetchMock.mockReset().mockImplementation(async () => answer(200, {}));
  assign.mockReset();
});
afterEach(() => {
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

const call = (i = 0) => {
  const [url, init] = fetchMock.mock.calls[i] as [string, RequestInit];
  return {
    path: url.replace(/^https?:\/\/[^/]+/, ""),
    method: init.method ?? "GET",
    body: init.body ? JSON.parse(init.body as string) : undefined,
  };
};

describe("admin API", () => {
  it("lists with paging and only the filters that are set", async () => {
    await admin.listOrgs({ q: "sun & co", status: "", page: 2 });
    expect(call().path).toBe("/api/v1/admin/orgs?q=sun+%26+co&page=2&page_size=50");
  });

  it("posts the reason to suspend and reactivate", async () => {
    await admin.suspendUser("u1", "fraud report");
    await admin.reactivateOrg("o1");
    await admin.endUserSessions("u1");
    expect(call(0)).toEqual({
      path: "/api/v1/admin/users/u1/suspend",
      method: "POST",
      body: { reason: "fraud report" },
    });
    expect(call(1)).toEqual({
      path: "/api/v1/admin/orgs/o1/reactivate",
      method: "POST",
      body: {},
    });
    expect(call(2).path).toBe("/api/v1/admin/users/u1/end-sessions");
  });

  it("words the guard codes", () => {
    const err = new ApiError("x", 409, { code: "cannot_suspend_self" });
    expect(admin.adminErrorMessage(err)).toBe("You can't suspend your own account.");
  });
});

describe("suspension redirect", () => {
  it("maps each 401 code to its login error, carrying only the notice", () => {
    expect(
      suspensionLoginUrl(401, { code: "account_suspended", reason: "secret", notice: "t.1" })
    ).toBe("/login?error=suspended&notice=t.1");
    expect(suspensionLoginUrl(401, { code: "org_suspended", notice: "t2" })).toBe(
      "/login?error=org_suspended&notice=t2"
    );
    expect(suspensionLoginUrl(401, { code: "account_suspended" })).toBe(
      "/login?error=suspended"
    );
    // a 403 on org switch, and a plain 401, are not this path
    expect(suspensionLoginUrl(403, { code: "org_suspended" })).toBeNull();
    expect(suspensionLoginUrl(401, "Not authenticated")).toBeNull();
  });

  it("leaves from any API call and from /auth/me", async () => {
    const detail = { code: "org_suspended", notice: "n" };
    fetchMock.mockImplementation(async () => answer(401, { detail }));
    await expect(apiFetch("/api/v1/documents")).rejects.toBeInstanceOf(ApiError);
    await expect(getMe()).rejects.toMatchObject({ status: 401 });
    expect(assign.mock.calls).toEqual([
      ["/login?error=org_suspended&notice=n"],
      ["/login?error=org_suspended&notice=n"],
    ]);
  });
});
