/** Plan 0023 FE-A3: the admin guard and the overview tiles. */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import * as api from "@/lib/api/admin";
import { host, mount, unmount } from "@/test/dom";

import { AdminShell } from "./admin-shell";
import { Overview } from "./overview";

vi.mock("@/lib/api/admin", async (original) => ({
  ...(await original<typeof import("@/lib/api/admin")>()),
  getOverview: vi.fn(),
}));
const auth = vi.hoisted(() => ({ admin: false, signedIn: true, hasOrg: true }));
vi.mock("@/lib/auth/auth-context", () => ({
  useAuth: () => ({
    user: auth.signedIn
      ? { name: "A B", email: "a@b.in", is_platform_admin: auth.admin }
      : null,
    isAuthenticated: auth.signedIn,
    isLoading: false,
    hasActiveOrg: auth.hasOrg,
    logout: vi.fn(),
  }),
}));
const nav = vi.hoisted(() => ({ replace: vi.fn(), notFound: vi.fn() }));
vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace: nav.replace }),
  usePathname: () => "/admin",
  notFound: () => {
    nav.notFound();
    throw new Error("NEXT_NOT_FOUND");
  },
}));

beforeEach(() => {
  vi.clearAllMocks();
  auth.admin = true;
  auth.signedIn = true;
  auth.hasOrg = true;
});
afterEach(unmount);

const shell = () =>
  mount(
    <AdminShell>
      <p>secret screen</p>
    </AdminShell>
  );

describe("AdminShell", () => {
  it("shows the header band and the screen to a platform admin", async () => {
    await shell();
    expect(host.textContent).toContain("Admin console");
    expect(host.textContent).toContain("All organizations");
    expect(host.textContent).toContain("Back to app");
    expect(host.textContent).toContain("secret screen");
  });

  it("is not-found for anyone else", async () => {
    auth.admin = false;
    vi.spyOn(console, "error").mockImplementation(() => {});
    await expect(shell()).rejects.toThrow("NEXT_NOT_FOUND");
    expect(nav.notFound).toHaveBeenCalled();
    expect(document.body.textContent).not.toContain("secret screen");
  });

  it("sends a signed-out visitor to login", async () => {
    auth.signedIn = false;
    await shell();
    expect(nav.replace).toHaveBeenCalledWith("/login");
    expect(host.textContent).not.toContain("secret screen");
  });
});

describe("Overview", () => {
  it("shows a tile for each count", async () => {
    vi.mocked(api.getOverview).mockResolvedValue({
      orgs: { total: 12, suspended: 2 },
      companies: { total: 30 },
      users: { total: 41, suspended: 3, platform_admins: 1 },
    });
    await mount(<Overview />);
    const tiles = [...host.querySelectorAll("dt")].map(
      (dt) => `${dt.textContent}=${dt.nextElementSibling!.textContent}`
    );
    expect(tiles).toEqual([
      "Organizations=12",
      "Suspended organizations=2",
      "Companies=30",
      "Users=41",
      "Suspended users=3",
      "Platform admins=1",
    ]);
  });
});

describe("an admin with no organization (AC2a)", () => {
  it("gets /admin with a way to set one up instead of Back to app", async () => {
    auth.hasOrg = false;
    await shell();
    expect(host.textContent).toContain("secret screen");
    expect(host.textContent).not.toContain("Back to app");
    expect(host.querySelector('a[href="/onboarding"]')).not.toBeNull();
  });
});
