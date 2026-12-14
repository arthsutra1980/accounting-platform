import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import OnboardingPage from "@/app/onboarding/page";
import * as auth from "@/lib/api/auth";
import { ApiError } from "@/lib/api/errors";
import { gstinProblem } from "@/lib/new-company";
import {
  $,
  button,
  choose,
  click,
  field,
  host,
  mount,
  submit,
  type,
  unmount,
} from "@/test/dom";

import { AddCompanyDialog } from "./add-company-dialog";

vi.mock("@/lib/api/auth", () => ({
  createCompany: vi.fn(),
  createOrg: vi.fn(),
}));
vi.mock("@/lib/auth/auth-context", () => ({
  useAuth: () => ({
    isAuthenticated: true,
    isLoading: false,
    hasActiveOrg: false,
    refetchMe: vi.fn(),
  }),
}));
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
}));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

const YEAR = {
  id: "fy-1",
  start_date: "2026-04-01",
  end_date: "2027-03-31",
  label: "FY 2026-27",
  status: "open" as const,
};

beforeEach(() => {
  vi.mocked(auth.createCompany)
    .mockReset()
    .mockResolvedValue({ financial_year: YEAR });
  vi.mocked(auth.createOrg)
    .mockReset()
    .mockResolvedValue({
      org: { id: "o1", name: "Mehta & Co" },
      active: { org_id: "o1", company_id: null },
    });
});
afterEach(() => unmount());

const value = (name: string) => field<HTMLInputElement>(name).value;
const alert = () => $('[role="alert"]')?.textContent;
const save = () => submit(field("name").closest("form"));
const sent = () => vi.mocked(auth.createCompany).mock.calls[0][1];

const onCreated = vi.fn();
const dialog = () =>
  mount(
    <AddCompanyDialog orgId="o1" onClose={vi.fn()} onCreated={onCreated} />
  );

describe("GSTIN check (mirrors the server)", () => {
  it("accepts the contract's GSTINs and rejects a wrong check digit", () => {
    expect(gstinProblem("27AAPFU0939F1ZV")).toBeNull();
    expect(gstinProblem("21AAAHN9743B1ZL")).toBeNull();
    expect(gstinProblem("27AAPFU0939F1ZA")).toMatch(/checksum/);
    expect(gstinProblem("27AAPFU")).toMatch(/length/);
  });
});

describe("Add company form (FE2)", () => {
  it("fills state, PAN and registration from the GSTIN", async () => {
    await dialog();
    await type("name", "  Mehra Traders ");
    await type("gstin", "27aapfu0939f1zv");
    expect(value("state_code")).toBe("27 · Maharashtra");
    expect(field<HTMLInputElement>("state_code").readOnly).toBe(true);
    expect(value("pan")).toBe("AAPFU0939F");
    expect(value("registration_type")).toBe("Regular");
    await click(
      $<HTMLInputElement>('[name="gst_filing_frequency"][value="quarterly"]')
    );
    await save();
    expect(sent()).toMatchObject({
      name: "Mehra Traders",
      gstin: "27AAPFU0939F1ZV",
      state_code: "27",
      pan: "AAPFU0939F",
      registration_type: "Regular",
      gst_filing_frequency: "quarterly",
      stock_enabled: true,
    });
    expect(sent().fy_start).toMatch(/^\d{4}-04-01$/);
    expect(onCreated).toHaveBeenCalledWith(
      { financial_year: YEAR },
      "Mehra Traders"
    );
  });

  it("without a GSTIN asks for the state and is Unregistered", async () => {
    await dialog();
    await type("name", "Kiran Stores");
    expect(value("registration_type")).toBe("Unregistered");
    expect($<HTMLOptionElement>('option[value="Regular"]')!.disabled).toBe(true);
    expect(host.textContent).toContain("needs a GSTIN");
    expect($('[name="gst_filing_frequency"]')).toBeNull();
    await save();
    expect(alert()).toContain("Choose the company's state");
    expect(auth.createCompany).not.toHaveBeenCalled();
    await choose("state_code", "29");
    await click(field("stock_enabled"));
    await choose("fy_month", "01");
    await save();
    expect(sent()).toMatchObject({
      gstin: "",
      state_code: "29",
      registration_type: "Unregistered",
      gst_filing_frequency: "monthly",
      stock_enabled: false,
    });
    expect(sent().fy_start).toMatch(/^\d{4}-01-01$/);
  });

  it("refuses a PAN that differs from the GSTIN's", async () => {
    await dialog();
    await type("name", "X");
    await type("gstin", "27AAPFU0939F1ZV");
    await type("pan", "ABCDE1234F");
    await save();
    expect(alert()).toBe("PAN does not match the GSTIN (characters 3–12).");
    expect(auth.createCompany).not.toHaveBeenCalled();
  });

  it.each([409, 422])("shows the server's %s detail", async (status) => {
    const detail = 'A company named "X" already exists in this organization.';
    vi.mocked(auth.createCompany).mockRejectedValue(
      new ApiError("generic", status, detail)
    );
    onCreated.mockReset();
    await dialog();
    await type("name", "X");
    await choose("state_code", "21");
    await save();
    expect(alert()).toBe(detail);
    expect(onCreated).not.toHaveBeenCalled();
    expect(button("Create company")!.disabled).toBe(false);
  });
});

describe("onboarding's first company (FE2)", () => {
  it("uses the same form, then shows Books ready", async () => {
    await mount(<OnboardingPage />);
    await type($<HTMLInputElement>("input[required]")!, "Mehta & Co");
    await submit($("form"));
    await type("name", "Sunrise");
    await type("gstin", "21AAAHN9743B1ZL");
    await save();
    expect(auth.createCompany).toHaveBeenCalledWith(
      "o1",
      expect.objectContaining({ name: "Sunrise", state_code: "21" })
    );
    expect(host.textContent).toContain("Your books are ready");
    expect(host.textContent).toContain("FY 2026-27");
  });
});
