/** Plan 0023 FE-A5: users list, detail, suspend / reactivate / end sessions. */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import * as api from "@/lib/api/admin";
import { ApiError } from "@/lib/api/errors";
import { $, button, choose, click, field, host, mount, submit, type, unmount } from "@/test/dom";

import { UserDetail, UserList } from "./users";

vi.mock("@/lib/api/admin", async (original) => ({
  ...(await original<typeof import("@/lib/api/admin")>()),
  listUsers: vi.fn(),
  getUser: vi.fn(),
  suspendUser: vi.fn(),
  reactivateUser: vi.fn(),
  endUserSessions: vi.fn(),
}));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
const push = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ push }) }));

const m = vi.mocked;
const membership = (org_id: string): api.AdminUserMembership => ({
  org_id,
  org_name: org_id,
  org_status: "active",
  role: "accountant",
  company_id: null,
  company_name: null,
  status: "active",
});
const USER: api.AdminUserDetail = {
  id: "u1",
  email: "asha@x.in",
  name: "Asha Rao",
  status: "active",
  is_platform_admin: false,
  created_at: "2026-10-01T09:00:00Z",
  org_count: 2,
  suspended_at: null,
  suspension_reason: null,
  memberships: [membership("o1"), membership("o2")],
  active_sessions: 3,
};
const SUSPENDED: api.AdminUserDetail = {
  ...USER,
  status: "suspended",
  suspended_at: "2026-12-17T10:00:00Z",
  suspension_reason: "fraud report",
  active_sessions: 0,
};
const dialog = () => $('[role="dialog"]')!;
const confirmButton = (label: string) => button(label, dialog())!;

beforeEach(() => {
  vi.clearAllMocks();
  m(api.listUsers).mockResolvedValue({ items: [USER], total: 60, page: 1, page_size: 50 });
  m(api.getUser).mockResolvedValue(USER);
});
afterEach(unmount);

describe("UserList", () => {
  it("has View and Suspend on each row; the row itself opens the user", async () => {
    await mount(<UserList />);
    const row = $("tbody tr")!;
    expect(row.querySelector('a[href="/admin/users/u1"]')!.textContent).toBe("View");
    await click(row.querySelector("td"));
    expect(push).toHaveBeenCalledWith("/admin/users/u1");
    m(api.suspendUser).mockResolvedValue(SUSPENDED);
    await click(button("Suspend", row));
    expect(dialog().textContent).toContain("2 orgs. All their sessions end now.");
    await type(field<HTMLInputElement>("reason"), "fraud report");
    await click(confirmButton("Suspend user"));
    expect(api.suspendUser).toHaveBeenCalledWith("u1", "fraud report");
  });

  it("offers no Suspend for a platform admin", async () => {
    m(api.listUsers).mockResolvedValue({
      items: [{ ...USER, is_platform_admin: true }],
      total: 1,
      page: 1,
      page_size: 50,
    });
    await mount(<UserList />);
    expect(button("Suspend", $("tbody tr")!)).toBeUndefined();
    expect($("tbody tr")!.textContent).toContain("Platform admin");
  });

  it("searches, filters and pages; a new filter goes back to page 1", async () => {
    await mount(<UserList />);
    await click(button("Next"));
    expect(api.listUsers).toHaveBeenLastCalledWith({ q: "", status: "", page: 2 });
    await type(field<HTMLInputElement>("q"), "asha");
    await submit($("form"));
    expect(api.listUsers).toHaveBeenLastCalledWith({ q: "asha", status: "", page: 1 });
    await choose("status", "invited");
    expect(api.listUsers).toHaveBeenLastCalledWith({ q: "asha", status: "invited", page: 1 });
  });
});

describe("UserDetail", () => {
  it("states the impact, requires a reason and sends it", async () => {
    m(api.suspendUser).mockResolvedValue(SUSPENDED);
    await mount(<UserDetail id="u1" />);
    await click(button("Suspend"));
    expect(dialog().textContent).toContain("2 orgs, 3 active sessions.");
    expect(dialog().textContent).toContain("The user(s) will see this reason.");
    expect(confirmButton("Suspend user").disabled).toBe(true);
    await type(field<HTMLInputElement>("reason"), "fraud report");
    m(api.getUser).mockResolvedValue(SUSPENDED);
    await click(confirmButton("Suspend user"));
    expect(api.suspendUser).toHaveBeenCalledWith("u1", "fraud report");
    expect(host.textContent).toContain("Reason: fraud report");
    expect(button("End sessions")!.disabled).toBe(true);
  });

  it("reactivates with an optional reason", async () => {
    m(api.getUser).mockResolvedValue(SUSPENDED);
    m(api.reactivateUser).mockResolvedValue(USER);
    await mount(<UserDetail id="u1" />);
    await click(button("Reactivate"));
    await type(field<HTMLInputElement>("reason"), "cleared");
    await click(confirmButton("Reactivate user"));
    expect(api.reactivateUser).toHaveBeenCalledWith("u1", "cleared");
  });

  it("ends sessions after a confirm", async () => {
    m(api.endUserSessions).mockResolvedValue({ ...USER, active_sessions: 0 });
    await mount(<UserDetail id="u1" />);
    await click(button("End sessions"));
    expect(api.endUserSessions).not.toHaveBeenCalled();
    await click(confirmButton("End sessions"));
    expect(api.endUserSessions).toHaveBeenCalledWith("u1");
    expect($('[role="dialog"]')).toBeNull();
  });

  it("words a guard refusal", async () => {
    m(api.suspendUser).mockRejectedValue(
      new ApiError("x", 409, { code: "target_is_platform_admin" })
    );
    await mount(<UserDetail id="u1" />);
    await click(button("Suspend"));
    await type(field<HTMLInputElement>("reason"), "fraud report");
    await click(confirmButton("Suspend user"));
    expect(dialog().textContent).toContain("This person is a platform admin.");
  });
});
