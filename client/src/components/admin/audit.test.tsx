/** Plan 0023 FE-A6: the audit table, the admins list and the role picker. */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import UsersPage from "@/app/(app)/users/page";
import * as api from "@/lib/api/admin";
import * as auth from "@/lib/api/auth";
import { $, button, choose, click, field, host, mount, submit, type, unmount } from "@/test/dom";

import { Admins } from "./admins";
import { AuditLog } from "./audit";

vi.mock("@/lib/api/admin", async (original) => ({
  ...(await original<typeof import("@/lib/api/admin")>()),
  listAudit: vi.fn(),
  listAdmins: vi.fn(),
}));
vi.mock("@/lib/api/auth", async (original) => ({
  ...(await original<typeof import("@/lib/api/auth")>()),
  listMembers: vi.fn(),
}));
vi.mock("@/lib/auth/auth-context", () => ({
  useAuth: () => ({
    activeOrg: { id: "o1", name: "Org", companies: [{ id: "c1", name: "Co" }] },
    isAdmin: true,
    isLoading: false,
  }),
}));
vi.mock("next/navigation", () => ({ useRouter: () => ({ replace: vi.fn() }) }));

const m = vi.mocked;
beforeEach(() => {
  vi.clearAllMocks();
  m(api.listAdmins).mockResolvedValue([{ id: "a1", email: "admin@x.in", name: "Ada" }]);
  m(api.listAudit).mockResolvedValue({
    items: [
      {
        id: "1",
        created_at: "2026-12-17T10:00:00Z",
        actor_user_id: "a1",
        actor_label: "admin@x.in",
        action: "user.suspend",
        target_type: "user",
        target_id: "u1",
        reason: "fraud report",
        before_json: { status: "active" },
        after_json: { status: "suspended" },
      },
    ],
    total: 1,
    page: 1,
    page_size: 50,
  });
});
afterEach(unmount);

describe("AuditLog", () => {
  it("lists entries and sends the chosen filters", async () => {
    await mount(<AuditLog />);
    expect(host.textContent).toContain("fraud report");
    expect(host.textContent).toContain('{"status":"active"} → {"status":"suspended"}');
    expect($('a[href="/admin/users/u1"]')).not.toBeNull();
    await choose("action", "user.suspend");
    await choose("actor_user_id", "a1");
    await type(field<HTMLInputElement>("from"), "2026-12-01");
    await type(field<HTMLInputElement>("to"), "2026-12-17");
    await submit($("form"));
    expect(api.listAudit).toHaveBeenLastCalledWith({
      target_type: "",
      target_id: "",
      actor_user_id: "a1",
      action: "user.suspend",
      from: new Date("2026-12-01T00:00:00").toISOString(),
      to: new Date("2026-12-17T23:59:59.999").toISOString(),
      page: 1,
    });
  });
});

describe("Admins", () => {
  it("lists admins with no way to change them", async () => {
    await mount(<Admins />);
    expect(host.textContent).toContain("admin@x.in");
    expect(host.querySelectorAll("button, input, select")).toHaveLength(0);
  });
});

describe("Users & access role picker", () => {
  it("does not offer Platform Admin, on a member or on an invitation", async () => {
    m(auth.listMembers).mockResolvedValue([
      {
        membership_id: "m1",
        user: { id: "u1", email: "a@x.in", name: "Asha" },
        company_id: "c1",
        company_name: "Co",
        role: "accountant",
        status: "active",
      },
    ]);
    await mount(<UsersPage />);
    await click(button("Invite worker"));
    const labels = [...host.querySelectorAll("option")].map((o) => o.textContent);
    expect(labels).toContain("Accountant");
    expect(labels).not.toContain("Platform Admin");
  });
});
