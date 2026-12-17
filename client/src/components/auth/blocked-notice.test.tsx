/** Plan 0023 FE-A2: the blocked login page and the Admin menu entry. */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import LoginPage from "@/app/(auth)/login/page";
import { UserMenu } from "@/components/shell/user-menu";
import * as api from "@/lib/api/auth";
import { $, click, host, mount, unmount } from "@/test/dom";

vi.mock("@/lib/api/auth", async (original) => ({
  ...(await original<typeof import("@/lib/api/auth")>()),
  getSuspensionNotice: vi.fn(),
}));
const auth = vi.hoisted(() => ({ admin: false }));
vi.mock("@/lib/auth/auth-context", () => ({
  useAuth: () => ({
    user: { name: "Asha Rao", email: "asha@x.in", is_platform_admin: auth.admin },
    isAuthenticated: false,
    isLoading: false,
    logout: vi.fn(),
  }),
}));
const nav = vi.hoisted(() => ({ query: "" }));
vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace: vi.fn() }),
  useSearchParams: () => new URLSearchParams(nav.query),
}));

const notice = vi.mocked(api.getSuspensionNotice);
beforeEach(() => {
  vi.clearAllMocks();
  auth.admin = false;
});
afterEach(unmount);

const open = async (query: string) => {
  nav.query = query;
  await mount(<LoginPage />);
  return host.textContent!;
};

describe("blocked login page", () => {
  it("shows message, reason as plain text, date and Contact support", async () => {
    notice.mockResolvedValue({
      kind: "user",
      message: "Your access has been suspended. Contact support.",
      reason: "<b>fraud report</b>",
      suspended_at: "2026-12-17T10:00:00Z",
    });
    const text = await open("error=suspended&notice=t1");
    expect(notice).toHaveBeenCalledWith("t1");
    expect(text).toContain("Your access has been suspended.");
    expect(text).toContain("Reason: <b>fraud report</b>");
    expect($("b")).toBeNull();
    expect(text).toContain("Suspended on 17 Dec 2026");
    expect(text).toContain("Contact support");
    expect(text).not.toContain("sign-in didn't complete");
  });

  it("says the access is back once reactivated", async () => {
    notice.mockResolvedValue({ kind: "org", active: true });
    expect(await open("error=org_suspended&notice=t")).toContain(
      "Your access is back — sign in again"
    );
  });

  it.each([
    ["error=suspended", "Your access has been suspended. Contact support."],
    ["error=org_suspended&notice=old", "Access to your organization has been suspended."],
  ])("shows the message alone without a readable notice (%s)", async (query, msg) => {
    notice.mockResolvedValue(null);
    const text = await open(query);
    expect(text).toContain(msg);
    expect(text).not.toContain("Reason:");
    expect(text).not.toContain("Suspended on");
  });
});

describe("user menu", () => {
  it.each([
    [true, true],
    [false, false],
  ])("platform admin %s shows Admin %s", async (admin, shown) => {
    auth.admin = admin;
    await mount(<UserMenu />);
    await click($('[aria-label="Account menu"]'));
    expect(!!$('a[href="/admin"]')).toBe(shown);
    expect(host.textContent).toContain("Log out");
  });
});
