/** Plan 0023 FE-B1: storage settings, usage per company and Change limit. */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import * as api from "@/lib/api/admin";
import { GIB, MIB } from "@/lib/storage";
import { $, button, click, field, host, mount, type, unmount } from "@/test/dom";

import { StorageScreen } from "./storage";

vi.mock("@/lib/api/admin", async (original) => ({
  ...(await original<typeof import("@/lib/api/admin")>()),
  listStorage: vi.fn(),
  getStorageSettings: vi.fn(),
  updateStorageSettings: vi.fn(),
  setStorageLimit: vi.fn(),
}));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

const m = vi.mocked;
const NO_LIMIT: api.StorageSettings = {
  default_limit_bytes: null,
  warn_percent: 80,
  updated_at: null,
  updated_by_email: null,
};
const COMPANY: api.AdminStorageCompany = {
  company_id: "c1",
  name: "Sunrise Pvt",
  retention_years: 8,
  used_bytes: 4 * GIB,
  documents_stored: 10,
  limit_mode: "default",
  limit_bytes: null,
  effective_limit_bytes: 5 * GIB,
  limit_source: "platform_default",
  percent: 80,
};
const dialog = () => $('[role="dialog"]')!;
const confirm = (label: string) => button(label, dialog())!;
const radio = (value: string) => $<HTMLInputElement>(`input[type="radio"][value="${value}"]`)!;
const settings = (s: Partial<api.StorageSettings> = {}) =>
  m(api.getStorageSettings).mockResolvedValue({ ...NO_LIMIT, ...s });

beforeEach(() => {
  vi.clearAllMocks();
  settings();
  m(api.listStorage).mockResolvedValue({
    items: [
      { org_id: "o1", name: "Sunrise", used_bytes: 4 * GIB, documents_stored: 10, companies: [COMPANY] },
    ],
    total: 1,
    page: 1,
    page_size: 50,
  });
  m(api.updateStorageSettings).mockResolvedValue(NO_LIMIT);
  m(api.setStorageLimit).mockResolvedValue(COMPANY);
});
afterEach(unmount);

describe("storage settings", () => {
  it("goes from no limit to a GB default and a new warning %", async () => {
    await mount(<StorageScreen />);
    expect(host.textContent).toContain("No limit");
    await click(button("Edit"));
    await type(field<HTMLInputElement>("reason"), "set the cap");
    expect(confirm("Save settings").disabled).toBe(true); // nothing changed
    await click(radio("limit"));
    await type(field<HTMLInputElement>("gb"), "0.05");
    expect(dialog().textContent).toContain("at least 100 MB");
    expect(confirm("Save settings").disabled).toBe(true);
    await type(field<HTMLInputElement>("gb"), "5");
    await type(field<HTMLInputElement>("warn"), "100");
    expect(confirm("Save settings").disabled).toBe(true);
    await type(field<HTMLInputElement>("warn"), "90");
    await click(confirm("Save settings"));
    expect(api.updateStorageSettings).toHaveBeenCalledWith({
      default_limit_bytes: 5 * GIB,
      warn_percent: 90,
      reason: "set the cap",
    });
  });

  it("removes the default, sending only what changed", async () => {
    settings({ default_limit_bytes: 5 * GIB });
    await mount(<StorageScreen />);
    await click(button("Edit"));
    await click(radio("none"));
    await type(field<HTMLInputElement>("reason"), "not decided yet");
    await click(confirm("Save settings"));
    expect(api.updateStorageSettings).toHaveBeenCalledWith({
      default_limit_bytes: null,
      reason: "not decided yet",
    });
  });
});

describe("company limits", () => {
  async function openDialog() {
    await mount(<StorageScreen />);
    await click(button("Show companies"));
    await click(button("Change limit", $('[data-company="c1"]')!));
  }

  it("lists usage, retention and the limit's source once expanded", async () => {
    await mount(<StorageScreen />);
    expect($('[data-company="c1"]')).toBeNull();
    await click(button("Show companies"));
    const row = $('[data-company="c1"]')!.textContent!;
    expect(row).toContain("8 years retention");
    expect(row).toContain("4 GB of 5 GB · 80%");
    expect(row).toContain("Default");
  });

  it("sets a custom limit, with the floor and the below-usage warning", async () => {
    settings({ default_limit_bytes: 5 * GIB });
    await openDialog();
    expect(dialog().textContent).toContain("Use platform default (5 GB)");
    await type(field<HTMLInputElement>("reason"), "trial account");
    expect(confirm("Change limit").disabled).toBe(true); // nothing changed
    await click(radio("custom"));
    await type(field<HTMLInputElement>("gb"), "0.01");
    expect(confirm("Change limit").disabled).toBe(true);
    await type(field<HTMLInputElement>("gb"), "1");
    expect(dialog().textContent).toContain("below current usage");
    await click(confirm("Change limit"));
    expect(api.setStorageLimit).toHaveBeenCalledWith("c1", {
      mode: "custom",
      limit_bytes: GIB,
      reason: "trial account",
    });
  });

  it("sets unlimited without a byte value", async () => {
    await openDialog();
    await click(radio("unlimited"));
    expect(dialog().textContent).not.toContain("below current usage");
    await type(field<HTMLInputElement>("reason"), "enterprise");
    await click(confirm("Change limit"));
    expect(api.setStorageLimit).toHaveBeenCalledWith("c1", {
      mode: "unlimited",
      reason: "enterprise",
    });
  });

  it("goes back to the platform default, warning when that is below usage", async () => {
    settings({ default_limit_bytes: 500 * MIB });
    m(api.listStorage).mockResolvedValue({
      items: [
        {
          org_id: "o1",
          name: "Sunrise",
          used_bytes: 4 * GIB,
          documents_stored: 10,
          companies: [{ ...COMPANY, limit_mode: "unlimited", effective_limit_bytes: null }],
        },
      ],
      total: 1,
      page: 1,
      page_size: 50,
    });
    await openDialog();
    await click(radio("default"));
    expect(dialog().textContent).toContain("below current usage");
    await type(field<HTMLInputElement>("reason"), "plan ended");
    await click(confirm("Change limit"));
    expect(api.setStorageLimit).toHaveBeenCalledWith("c1", { mode: "default", reason: "plan ended" });
  });
});
