/** Plan 0021 FE5/FE6: document retention in Settings (AC3–AC6). */
import { toast } from "sonner";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import * as r from "@/lib/api/retention";
import { ApiError } from "@/lib/api/errors";
import {
  COMPANY_RETENTION,
  ORG_RETENTION,
  preview,
} from "@/test/fixtures/retention";
import { $, button, click, flush, host, mount, unmount } from "@/test/dom";

import { OrgRetentionDefault, RetentionCard } from "./retention-card";

vi.mock("@/lib/api/retention", async (original) => ({
  ...(await original<typeof import("@/lib/api/retention")>()),
  getCompanyRetention: vi.fn(),
  previewCompanyRetention: vi.fn(),
  patchCompanyRetention: vi.fn(),
  getOrgRetention: vi.fn(),
  previewOrgRetention: vi.fn(),
  patchOrgRetention: vi.fn(),
}));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
const auth = vi.hoisted(() => ({ orgRole: "org_admin" as string | null }));
vi.mock("@/lib/auth/auth-context", () => ({
  useAuth: () => ({
    activeCompany: { id: "c1", name: "Co", role: "org_admin" },
    activeOrg: { id: "o1", role: auth.orgRole },
  }),
}));

const m = vi.mocked;
const select = (name: string) =>
  $<HTMLSelectElement>(`select[name="${name}"]`)!;
async function pick(name: string, value: string) {
  const el = select(name);
  const { act } = await import("react");
  act(() => {
    Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, "value")!.set!.call(
      el,
      value
    );
    el.dispatchEvent(new Event("change", { bubbles: true }));
  });
  await flush();
}
const dialog = () => $('[role="dialog"]');

beforeEach(() => {
  vi.clearAllMocks();
  auth.orgRole = "org_admin";
  m(r.getCompanyRetention).mockResolvedValue(COMPANY_RETENTION);
  m(r.getOrgRetention).mockResolvedValue(ORG_RETENTION);
});
afterEach(unmount);

describe("RetentionCard (company)", () => {
  it("shows the options, the help text and the effective default", async () => {
    await mount(<RetentionCard />);
    const opts = [...select("document_retention").options].map((o) => o.text);
    expect(opts).toEqual([
      "Organization default (8 years)",
      "8 years",
      "10 years",
      "12 years",
    ]);
    expect(select("document_retention").value).toBe("default");
    expect(host.textContent).toContain(
      "Invoices that became vouchers are kept for this long after the end of their financial year."
    );
    expect(button("Save")!.disabled).toBe(true); // unchanged
  });

  it("is read-only without can_edit", async () => {
    m(r.getCompanyRetention).mockResolvedValue({
      ...COMPANY_RETENTION,
      can_edit: false,
      inherited: false,
      years: 10,
    });
    await mount(<RetentionCard />);
    expect($("select")).toBeNull();
    expect(button("Save")).toBeUndefined();
    expect(host.textContent).toContain("10 years");
    expect(host.textContent).toContain(
      "Only an organization owner or admin can change this."
    );
  });

  it("raising saves directly and toasts", async () => {
    m(r.previewCompanyRetention).mockResolvedValue(
      preview({ years_after: 10, lowering: false })
    );
    m(r.patchCompanyRetention).mockResolvedValue({
      ...COMPANY_RETENTION,
      years: 10,
      inherited: false,
    });
    await mount(<RetentionCard />);
    await pick("document_retention", "10");
    await click(button("Save"));
    expect(dialog()).toBeNull();
    expect(r.patchCompanyRetention).toHaveBeenCalledWith(10, undefined);
    expect(toast.success).toHaveBeenCalledWith("Retention set to 10 years");
    expect(select("document_retention").value).toBe("10");
  });

  it("choosing the org default sends null", async () => {
    m(r.getCompanyRetention).mockResolvedValue({
      ...COMPANY_RETENTION,
      years: 12,
      inherited: false,
    });
    m(r.previewCompanyRetention).mockResolvedValue(preview({ years_after: 8, lowering: true, eligible_count: 0 }));
    m(r.patchCompanyRetention).mockResolvedValue(COMPANY_RETENTION);
    await mount(<RetentionCard />);
    await pick("document_retention", "default");
    await click(button("Save"));
    expect(r.previewCompanyRetention).toHaveBeenCalledWith(null);
    await click(button("Lower retention"));
    expect(r.patchCompanyRetention).toHaveBeenCalledWith(null, 0);
  });

  it("lowering with originals affected: confirm dialog carries the count", async () => {
    m(r.getCompanyRetention).mockResolvedValue({
      ...COMPANY_RETENTION,
      years: 10,
      inherited: false,
    });
    m(r.previewCompanyRetention).mockResolvedValue(
      preview({ lowering: true, eligible_count: 3 })
    );
    m(r.patchCompanyRetention).mockResolvedValue({
      ...COMPANY_RETENTION,
      inherited: false,
    });
    await mount(<RetentionCard />);
    await pick("document_retention", "8");
    await click(button("Save"));
    expect(r.patchCompanyRetention).not.toHaveBeenCalled();
    expect(dialog()!.textContent).toContain(
      "3 stored originals will become eligible for deletion. They’ll be deleted on or after 22 Dec 2026."
    );
    await click(button("Lower retention"));
    expect(r.patchCompanyRetention).toHaveBeenCalledWith(8, 3);
    expect(dialog()).toBeNull();
    expect(toast.success).toHaveBeenCalledWith("Retention set to 8 years");
  });

  it("Cancel keeps the old value and writes nothing", async () => {
    m(r.getCompanyRetention).mockResolvedValue({
      ...COMPANY_RETENTION,
      years: 10,
      inherited: false,
    });
    m(r.previewCompanyRetention).mockResolvedValue(
      preview({ lowering: true, eligible_count: 2 })
    );
    await mount(<RetentionCard />);
    await pick("document_retention", "8");
    await click(button("Save"));
    await click(button("Cancel"));
    expect(dialog()).toBeNull();
    expect(r.patchCompanyRetention).not.toHaveBeenCalled();
  });

  it("lowering with nothing affected still confirms", async () => {
    m(r.getCompanyRetention).mockResolvedValue({
      ...COMPANY_RETENTION,
      years: 12,
      inherited: false,
    });
    m(r.previewCompanyRetention).mockResolvedValue(
      preview({ lowering: true, eligible_count: 0 })
    );
    await mount(<RetentionCard />);
    await pick("document_retention", "10");
    await click(button("Save"));
    expect(dialog()!.textContent).toContain("No stored originals are affected");
    expect(button("Lower retention")).toBeDefined();
  });

  it("a 409 confirm_lower re-shows the dialog with the new count", async () => {
    m(r.getCompanyRetention).mockResolvedValue({
      ...COMPANY_RETENTION,
      years: 10,
      inherited: false,
    });
    m(r.previewCompanyRetention).mockResolvedValue(
      preview({ lowering: true, eligible_count: 3 })
    );
    const detail = {
      code: "confirm_lower",
      eligible_count: 4,
      delete_not_before: "2026-12-23",
      message: "4 stored originals …",
    };
    m(r.patchCompanyRetention)
      .mockRejectedValueOnce(new ApiError("4 stored originals …", 409, detail))
      .mockResolvedValueOnce({ ...COMPANY_RETENTION, inherited: false });
    await mount(<RetentionCard />);
    await pick("document_retention", "8");
    await click(button("Save"));
    await click(button("Lower retention"));
    expect(r.patchCompanyRetention).toHaveBeenLastCalledWith(8, 3);
    expect(dialog()!.textContent).toContain("4 stored originals will become eligible");
    expect(dialog()!.textContent).toContain("23 Dec 2026");
    await click(button("Lower retention"));
    expect(r.patchCompanyRetention).toHaveBeenLastCalledWith(8, 4);
    expect(dialog()).toBeNull();
  });

  it("a 403 toasts the server's detail", async () => {
    m(r.previewCompanyRetention).mockRejectedValue(
      new ApiError("You don't have access to do that.", 403, "Insufficient permissions")
    );
    await mount(<RetentionCard />);
    await pick("document_retention", "10");
    await click(button("Save"));
    expect(toast.error).toHaveBeenCalledWith("Insufficient permissions");
    expect(dialog()).toBeNull();
  });
});

describe("OrgRetentionDefault (Companies tab)", () => {
  it("shows the default and how many companies follow it", async () => {
    await mount(<OrgRetentionDefault />);
    expect(select("org_document_retention").value).toBe("8");
    expect(host.textContent).toContain("(3 companies follow it)");
  });

  it("is read-only without retention:manage", async () => {
    auth.orgRole = "accountant";
    await mount(<OrgRetentionDefault />);
    expect($("select")).toBeNull();
    expect(host.textContent).toContain("8 years");
    expect(host.textContent).toContain("Only an organization owner or admin");
  });

  it("is read-only when the server says can_edit false", async () => {
    m(r.getOrgRetention).mockResolvedValue({ ...ORG_RETENTION, can_edit: false });
    await mount(<OrgRetentionDefault />);
    expect($("select")).toBeNull();
  });

  it("raising saves directly", async () => {
    m(r.previewOrgRetention).mockResolvedValue(preview({ years_after: 10 }));
    m(r.patchOrgRetention).mockResolvedValue({ ...ORG_RETENTION, years: 10 });
    await mount(<OrgRetentionDefault />);
    await pick("org_document_retention", "10");
    expect(r.patchOrgRetention).toHaveBeenCalledWith("o1", 10, undefined);
    expect(toast.success).toHaveBeenCalledWith("Organization default set to 10 years");
    expect(select("org_document_retention").value).toBe("10");
  });

  it("lowering confirms, then sends the count; 409 re-confirms", async () => {
    m(r.getOrgRetention).mockResolvedValue({ ...ORG_RETENTION, years: 12 });
    m(r.previewOrgRetention).mockResolvedValue(
      preview({ lowering: true, eligible_count: 5 })
    );
    m(r.patchOrgRetention)
      .mockRejectedValueOnce(
        new ApiError("x", 409, {
          code: "confirm_lower",
          eligible_count: 6,
          delete_not_before: "2026-12-22",
          message: "x",
        })
      )
      .mockResolvedValueOnce({ ...ORG_RETENTION, years: 8 });
    await mount(<OrgRetentionDefault />);
    await pick("org_document_retention", "8");
    expect(dialog()!.textContent).toContain("5 stored originals");
    expect(r.patchOrgRetention).not.toHaveBeenCalled();
    await click(button("Lower retention"));
    expect(r.patchOrgRetention).toHaveBeenLastCalledWith("o1", 8, 5);
    expect(dialog()!.textContent).toContain("6 stored originals");
    await click(button("Lower retention"));
    expect(r.patchOrgRetention).toHaveBeenLastCalledWith("o1", 8, 6);
    expect(dialog()).toBeNull();
  });

  it("Cancel leaves the old value", async () => {
    m(r.getOrgRetention).mockResolvedValue({ ...ORG_RETENTION, years: 12 });
    m(r.previewOrgRetention).mockResolvedValue(
      preview({ lowering: true, eligible_count: 1 })
    );
    await mount(<OrgRetentionDefault />);
    await pick("org_document_retention", "8");
    await click(button("Cancel"));
    expect(select("org_document_retention").value).toBe("12");
    expect(r.patchOrgRetention).not.toHaveBeenCalled();
  });
});
