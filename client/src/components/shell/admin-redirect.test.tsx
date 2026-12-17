/** Plan 0023 AC2a: a platform admin with no org goes to /admin, not onboarding. */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import AppLayout from "@/app/(app)/layout";
import { mount, unmount } from "@/test/dom";

const auth = vi.hoisted(() => ({ admin: true }));
vi.mock("@/lib/auth/auth-context", () => ({
  useAuth: () => ({
    user: { is_platform_admin: auth.admin },
    isAuthenticated: true,
    isLoading: false,
    hasActiveOrg: false,
  }),
}));
const nav = vi.hoisted(() => ({ replace: vi.fn() }));
vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace: nav.replace, push: vi.fn() }),
  usePathname: () => "/invoices",
}));
vi.mock("@/lib/use-shortcuts", () => ({ useGlobalShortcuts: () => {} }));

beforeEach(() => vi.clearAllMocks());
afterEach(unmount);

describe("app shell without an org", () => {
  it.each([
    [true, "/admin"],
    [false, "/onboarding"],
  ])("platform admin %s → %s", async (admin, to) => {
    auth.admin = admin;
    await mount(<AppLayout>x</AppLayout>);
    expect(nav.replace).toHaveBeenCalledWith(to);
  });
});
