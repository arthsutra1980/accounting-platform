import { afterEach, describe, expect, it, vi } from "vitest";

import { $, button, click, host, mount, unmount } from "@/test/dom";

import { BooksReady } from "./books-ready";

afterEach(() => unmount());

describe("onboarding done step (FE7)", () => {
  it("shows the FY the company was created with", async () => {
    const onContinue = vi.fn();
    await mount(
      <BooksReady
        year={{
          id: "fy-1",
          start_date: "2026-04-01",
          end_date: "2027-03-31",
          label: "FY 2026-27",
          status: "open",
        }}
        onContinue={onContinue}
      />
    );
    expect(host.textContent).toContain("Your books are ready");
    expect(host.textContent).toContain("FY 2026-27");
    expect($("a")!.getAttribute("href")).toBe("/settings?tab=opening-balances");
    await click(button("Go to the inbox"));
    expect(onContinue).toHaveBeenCalled();
  });

  it("without a year (older backend) points to Set up books", async () => {
    await mount(<BooksReady year={null} onContinue={vi.fn()} />);
    expect($("a")!.getAttribute("href")).toBe("/settings?tab=financial-years");
  });
});
