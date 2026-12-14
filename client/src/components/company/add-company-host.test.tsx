import { act } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { authMock } from "@/lib/api/auth-mock";
import { AuthProvider, useAuth } from "@/lib/auth/auth-context";
import { useUI } from "@/lib/store/ui";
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

import { AddCompanyHost } from "./add-company-host";

const toast = vi.hoisted(() => ({ success: vi.fn(), error: vi.fn() }));
vi.mock("sonner", () => ({ toast }));
vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }) }));

function Active() {
  const { activeCompany } = useAuth();
  return <p data-testid="active">{activeCompany?.name}</p>;
}

/** The mock answers after a short delay. */
const settle = () => act(() => new Promise((r) => setTimeout(r, 700)));

beforeEach(async () => {
  vi.stubEnv("NEXT_PUBLIC_AUTH_MOCK", "1");
  authMock.reset();
  authMock.signIn();
  const { org } = await authMock.createOrg("Mehta & Co");
  await authMock.createCompany(org.id, {
    name: "Sunrise",
    gstin: "21AAAHN9743B1ZL",
    pan: "",
    fy_start: "2026-04-01",
  });
  useUI.setState({ addCompanyOpen: true });
});
afterEach(() => {
  unmount();
  vi.unstubAllEnvs();
});

describe("after creating a company (FE4)", () => {
  it("switches to it and shows Books ready until Done", async () => {
    await mount(
      <AuthProvider>
        <Active />
        <AddCompanyHost />
      </AuthProvider>
    );
    await settle();
    expect($('[data-testid="active"]')!.textContent).toBe("Sunrise");

    await type("name", "Kiran Stores");
    await choose("state_code", "29");
    await choose("fy_year", "2026");
    await submit(field("name").closest("form"));
    await settle();

    expect($('[data-testid="active"]')!.textContent).toBe("Kiran Stores");
    expect(toast.success).toHaveBeenCalledWith("Switched to Kiran Stores");
    expect(host.textContent).toContain("Your books are ready");
    expect(host.textContent).toContain("FY 2026-27");
    const link = $<HTMLAnchorElement>("a")!;
    expect(link.textContent).toBe("Set opening balances");
    expect(link.getAttribute("href")).toBe("/settings?tab=opening-balances");

    await click(button("Done"));
    expect(useUI.getState().addCompanyOpen).toBe(false);
    expect($('[role="dialog"]')).toBeNull();
  });
});
