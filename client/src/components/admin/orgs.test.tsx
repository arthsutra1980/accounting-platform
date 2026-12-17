/** Plan 0023 FE-A4: organizations list, detail and suspend / reactivate. */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import * as api from "@/lib/api/admin";
import { ApiError } from "@/lib/api/errors";
import { $, button, choose, click, field, host, mount, submit, type, unmount } from "@/test/dom";

import { OrgDetail, OrgList } from "./orgs";

vi.mock("@/lib/api/admin", async (original) => ({
  ...(await original<typeof import("@/lib/api/admin")>()),
  listOrgs: vi.fn(),
  getOrg: vi.fn(),
  suspendOrg: vi.fn(),
  reactivateOrg: vi.fn(),
}));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
const push = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ push }) }));

const m = vi.mocked;
const ORG: api.AdminOrgDetail = {
  id: "o1",
  name: "Sunrise",
  org_type: "business",
  status: "active",
  created_at: "2026-10-01T09:00:00Z",
  company_count: 1,
  member_count: 2,
  suspended_at: null,
  suspension_reason: null,
  suspended_by_email: null,
  companies: [{ id: "c1", name: "Sunrise Pvt", gstin: null, created_at: "2026-10-01T09:00:00Z" }],
  members: ["u1", "u1", "u2"].map((u, i) => ({
    user_id: u,
    email: `${u}@x.in`,
    name: u,
    user_status: "active" as const,
    role: "accountant" as const,
    company_id: i ? "c1" : null,
    membership_status: "active" as const,
  })),
};
const SUSPENDED: api.AdminOrgDetail = {
  ...ORG,
  status: "suspended",
  suspended_at: "2026-12-17T10:00:00Z",
  suspension_reason: "unpaid invoices",
  suspended_by_email: "admin@x.in",
};
const dialog = () => $('[role="dialog"]')!;
const confirmButton = (label: string) => button(label, dialog())!;

beforeEach(() => {
  vi.clearAllMocks();
  m(api.listOrgs).mockResolvedValue({ items: [ORG], total: 1, page: 1, page_size: 50 });
  m(api.getOrg).mockResolvedValue(ORG);
});
afterEach(unmount);

describe("OrgList", () => {
  it("opens an org from its row, but not when a row button is clicked", async () => {
    await mount(<OrgList />);
    await click($("tbody tr td"));
    expect(push).toHaveBeenCalledWith("/admin/orgs/o1");
    push.mockClear();
    await click(button("Suspend", $("tbody tr")!));
    expect(push).not.toHaveBeenCalled();
  });

  it("suspends straight from the list, with the impact and a reason", async () => {
    m(api.suspendOrg).mockResolvedValue(SUSPENDED);
    await mount(<OrgList />);
    await click(button("Suspend", $("tbody tr")!));
    expect(dialog().textContent).toContain("2 members will be signed out, OCR paused.");
    await type(field<HTMLInputElement>("reason"), "unpaid invoices");
    await click(confirmButton("Suspend organization"));
    expect(api.suspendOrg).toHaveBeenCalledWith("o1", "unpaid invoices");
  });

  it("searches and filters by status", async () => {
    await mount(<OrgList />);
    expect($("tbody tr")!.textContent).toContain("Sunrise");
    expect($('a[href="/admin/orgs/o1"]')!.textContent).toBe("View");
    await type(field<HTMLInputElement>("q"), " sun ");
    await submit($("form"));
    expect(api.listOrgs).toHaveBeenLastCalledWith({ q: "sun", status: "", page: 1 });
    await choose("status", "suspended");
    expect(api.listOrgs).toHaveBeenLastCalledWith({ q: "sun", status: "suspended", page: 1 });
  });
});

describe("OrgDetail", () => {
  it("states the impact, checks the reason and sends it", async () => {
    m(api.suspendOrg).mockResolvedValue(SUSPENDED);
    await mount(<OrgDetail id="o1" />);
    await click(button("Suspend"));
    expect(dialog().textContent).toContain("2 members will be signed out, OCR paused.");
    expect(dialog().textContent).toContain("The user(s) will see this reason.");
    await type(field<HTMLInputElement>("reason"), "  abcd  ");
    expect(confirmButton("Suspend organization").disabled).toBe(true);
    await type(field<HTMLInputElement>("reason"), "  unpaid invoices ");
    m(api.getOrg).mockResolvedValue(SUSPENDED);
    await click(confirmButton("Suspend organization"));
    expect(api.suspendOrg).toHaveBeenCalledWith("o1", "unpaid invoices");
    expect($('[role="dialog"]')).toBeNull();
    expect(host.textContent).toContain("Reason: unpaid invoices");
    expect(button("Reactivate")).toBeDefined();
  });

  it("reactivates without a reason", async () => {
    m(api.getOrg).mockResolvedValue(SUSPENDED);
    m(api.reactivateOrg).mockResolvedValue(ORG);
    await mount(<OrgDetail id="o1" />);
    await click(button("Reactivate"));
    await click(confirmButton("Reactivate organization"));
    expect(api.reactivateOrg).toHaveBeenCalledWith("o1", "");
  });

  it("keeps a refusal inside the dialog", async () => {
    m(api.suspendOrg).mockRejectedValue(new ApiError("x", 409, { code: "already_suspended" }));
    await mount(<OrgDetail id="o1" />);
    await click(button("Suspend"));
    await type(field<HTMLInputElement>("reason"), "fraud report");
    await click(confirmButton("Suspend organization"));
    expect(dialog().textContent).toContain("Already suspended.");
  });
});
