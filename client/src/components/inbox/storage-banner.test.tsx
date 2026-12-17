/** Plan 0023 FE-B2: the company's storage warning, blocked state and the 409. */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import DocumentInboxPage from "@/app/(app)/invoices/page";
import { UploadDropzone } from "@/components/invoices/upload-dropzone";
import { extract } from "@/lib/api";
import { getCompanyStorage } from "@/lib/api/company-storage";
import { $, button, host, mount, unmount } from "@/test/dom";

import { StorageBanner } from "./storage-banner";

vi.mock("@/lib/api/company-storage", () => ({
  getCompanyStorage: vi.fn(),
  STORAGE_QUIET: [403, 404],
}));
vi.mock("@/lib/auth/auth-context", () => ({
  useAuth: () => ({ activeCompany: { id: "c1", name: "Sunrise" } }),
}));
vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }) }));
// the list below the upload controls isn't under test
vi.mock("@/components/inbox/inbox-view", () => ({
  InboxView: () => null,
  PaneHeading: () => null,
}));

const at = (percent: number, warn = 80, limit: number | null = 1000 * 1024) =>
  vi.mocked(getCompanyStorage).mockResolvedValue({
    used_bytes: percent * 10 * 1024,
    limit_bytes: limit,
    percent: limit === null ? null : percent,
    warn_percent: warn,
  });
const dropzone = () => $('[role="button"]')!;

beforeEach(() => vi.clearAllMocks());
afterEach(() => {
  unmount();
  vi.unstubAllGlobals();
});

describe("StorageBanner", () => {
  it.each([
    [79, 80, ""],
    [80, 80, "Storage: 800 KB of 1000 KB used."],
    [80, 90, ""],
    [90, 90, "Storage: 900 KB of 1000 KB used."],
  ])("at %i%% with a %i%% threshold", async (percent, warn, text) => {
    at(percent, warn);
    await mount(<StorageBanner companyId="c1" />);
    expect(host.textContent).toBe(text);
  });

  it("says nothing when unlimited", async () => {
    at(500, 80, null);
    await mount(<StorageBanner companyId="c1" />);
    expect(host.textContent).toBe("");
  });
});

describe("upload controls", () => {
  it.each([
    [99, false],
    [100, true],
  ])("inbox button at %i%% → disabled %s", async (percent, disabled) => {
    at(percent);
    await mount(<DocumentInboxPage />);
    expect(button("Upload invoices")!.disabled).toBe(disabled);
    expect(!!$('[role="alert"]')).toBe(disabled);
  });

  it("blocks the dropzone at 100%, with the server's wording", async () => {
    at(100);
    await mount(<UploadDropzone />);
    expect($('[role="alert"]')!.textContent).toBe(
      "This company has reached its storage limit (1000 KB of 1000 KB). Ask your administrator to free space or raise the limit."
    );
    expect(dropzone().getAttribute("aria-disabled")).toBe("true");
    expect($<HTMLInputElement>('input[type="file"]')!.disabled).toBe(true);
  });

  it("leaves the dropzone usable below the limit", async () => {
    at(80);
    await mount(<UploadDropzone />);
    expect(dropzone().getAttribute("aria-disabled")).toBe("false");
    expect(host.textContent).toContain("800 KB of 1000 KB used");
  });
});

describe("the 409 from /extract", () => {
  it("surfaces the server's message", async () => {
    const message = "This company has reached its storage limit (4.9 GB of 5 GB).";
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        new Response(
          JSON.stringify({ detail: { code: "storage_limit_reached", message } }),
          { status: 409 }
        )
      )
    );
    await expect(extract([new File(["x"], "a.pdf")])).rejects.toMatchObject({
      status: 409,
      message,
    });
  });
});
