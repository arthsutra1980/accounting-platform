import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ReviewIssues } from "./review-issues";
import { buildReviewIssues } from "@/lib/review-issues";
import { utkalExceptions } from "@/test/fixtures/review";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT =
  true;

let root: Root;
let host: HTMLDivElement;
beforeEach(() => {
  host = document.createElement("div");
  document.body.appendChild(host);
  root = createRoot(host);
});
afterEach(() => {
  act(() => root.unmount());
  host.remove();
});

const show = (node: React.ReactNode) => act(() => root.render(node));
const buttons = () =>
  [...host.querySelectorAll("button")].map((b) => b.textContent);

describe("ReviewIssues", () => {
  const issues = buildReviewIssues(utkalExceptions);

  it("renders the UTKAL case as three calm sections", () => {
    show(<ReviewIssues issues={issues} onEdit={vi.fn()} onDiscard={vi.fn()} />);
    expect(
      [...host.querySelectorAll("h5")].map((h) => h.textContent)
    ).toEqual(["Fix before posting", "Worth checking", "Optional"]);
    expect(
      host.querySelector("[data-exception-count]")!.textContent
    ).toBe("Needs review · 2 to fix");
    expect(host.querySelector(".bg-danger-bg")).toBeNull();
    for (const e of utkalExceptions) expect(host.textContent).toContain(e.code);
    expect(buttons()).toEqual([
      "Discard",
      "It's mine, set sale or purchase",
      "Set place of supply",
      "Add line items",
      "Add pincode",
    ]);
  });

  it("offers no action it has no handler for", () => {
    show(<ReviewIssues issues={issues} />);
    expect(buttons()).toEqual([]);
  });

  it("counts checks when there is nothing to fix", () => {
    show(
      <ReviewIssues
        issues={buildReviewIssues([
          { code: "TOTAL_MISMATCH", severity: "warning", message: "x" },
        ])}
      />
    );
    expect(host.querySelector("[data-exception-count]")!.textContent).toBe(
      "1 to check"
    );
  });

  it("renders nothing for a clean invoice", () => {
    show(<ReviewIssues issues={buildReviewIssues([])} />);
    expect(host.innerHTML).toBe("");
  });
});
