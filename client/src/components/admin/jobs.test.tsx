/** Plan 0023 FE-B1: stuck / failed jobs and Re-queue. */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import * as api from "@/lib/api/admin";
import { ApiError } from "@/lib/api/errors";
import { $, button, choose, click, host, mount, unmount } from "@/test/dom";

import { Jobs } from "./jobs";

vi.mock("@/lib/api/admin", async (original) => ({
  ...(await original<typeof import("@/lib/api/admin")>()),
  listJobs: vi.fn(),
  listOrgOptions: vi.fn(),
  requeueDocument: vi.fn(),
}));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

const m = vi.mocked;
const JOB: api.AdminJob = {
  document_id: "d1",
  org_id: "o1",
  org_name: "Sunrise",
  org_status: "active",
  company_id: "c1",
  company_name: "Sunrise Pvt",
  filename: "bill.pdf",
  status: "failed",
  extraction_attempts: 5,
  updated_at: "2026-12-17T09:00:00Z",
  idle_for_seconds: 5400,
  last_error_code: "ocr_failed",
};
const PAUSED: api.AdminJob = {
  ...JOB,
  document_id: "d2",
  org_status: "suspended",
  filename: "paused.pdf",
  status: "queued",
};
const rows = () => [...host.querySelectorAll("tbody tr")];
const dialog = () => $('[role="dialog"]');

beforeEach(() => {
  vi.clearAllMocks();
  m(api.listJobs).mockResolvedValue({ items: [JOB, PAUSED], capped: false });
  m(api.listOrgOptions).mockResolvedValue([{ id: "o1", name: "Sunrise" }]);
});
afterEach(unmount);

describe("Jobs", () => {
  it("shows idle time and the last error, and filters by state and org", async () => {
    await mount(<Jobs />);
    expect(rows()[0].textContent).toContain("1 h 30 min");
    expect(rows()[0].textContent).toContain("ocr_failed");
    await choose("state", "failed");
    expect(api.listJobs).toHaveBeenLastCalledWith({ state: "failed", org_id: undefined });
    await choose("org", "o1");
    expect(api.listJobs).toHaveBeenLastCalledWith({ state: "failed", org_id: "o1" });
  });

  it("badges a suspended org and offers it no Re-queue", async () => {
    await mount(<Jobs />);
    expect(rows()[1].textContent).toContain("suspended");
    expect(button("Re-queue", rows()[1])).toBeUndefined();
  });

  it("re-queues only after the confirm", async () => {
    m(api.requeueDocument).mockResolvedValue({});
    await mount(<Jobs />);
    await click(button("Re-queue", rows()[0]));
    expect(api.requeueDocument).not.toHaveBeenCalled();
    await click(button("Re-queue document", dialog()!));
    expect(api.requeueDocument).toHaveBeenCalledWith(JOB);
    expect(dialog()).toBeNull();
  });

  it("keeps a refusal in the dialog, and says when the list is capped", async () => {
    m(api.listJobs).mockResolvedValue({ items: [JOB], capped: true });
    m(api.requeueDocument).mockRejectedValue(
      new ApiError("x", 409, { code: "not_requeueable" })
    );
    await mount(<Jobs />);
    expect(host.textContent).toContain("first 500");
    await click(button("Re-queue", rows()[0]));
    await click(button("Re-queue document", dialog()!));
    expect(dialog()!.textContent).toContain("can't be re-queued");
  });
});
