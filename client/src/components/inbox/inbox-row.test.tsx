import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { InboxRow } from "./inbox-row";
import * as api from "@/lib/api";
import type { DocumentRow } from "@/lib/api/auth-types";

vi.mock("@/lib/api", async (original) => ({
  ...(await original<typeof import("@/lib/api")>()),
  getDocument: vi.fn(),
}));

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT =
  true;

const row = (id: string, over: Partial<DocumentRow> = {}): DocumentRow => ({
  id,
  filename: `${id}.pdf`,
  kind: "invoice",
  status: "extracted",
  created_at: null,
  confidence: null,
  vouchers: [],
  invoice_count: 1,
  party_name: "Acme Traders",
  invoice_number: "A-1",
  total: 1180,
  party_is_new: null,
  stale: false,
  ...over,
});

let root: Root;
let host: HTMLDivElement;

beforeEach(() => {
  vi.mocked(api.getDocument).mockReset();
  host = document.createElement("div");
  document.body.appendChild(host);
  root = createRoot(host);
});
afterEach(() => {
  act(() => root.unmount());
  host.remove();
});

describe("InboxRow", () => {
  it("reads the new-party flag from the list, with no detail request per row", async () => {
    const rows = [
      row("a", { party_is_new: true }),
      row("b", { party_is_new: false, status: "reviewed" }),
      row("c", { party_is_new: null }),
    ];
    act(() => {
      root.render(
        <QueryClientProvider client={new QueryClient()}>
          <ul>
            {rows.map((d) => (
              <InboxRow key={d.id} doc={d} selected={false} onSelect={() => {}} />
            ))}
          </ul>
        </QueryClientProvider>
      );
    });
    await act(async () => {
      await new Promise((r) => setTimeout(r, 0));
    });

    expect(api.getDocument).not.toHaveBeenCalled();
    const [a, b, c] = [...host.querySelectorAll("li")];
    expect(a.querySelector('[data-indicator="new-party"]')).not.toBeNull();
    expect(b.querySelector('[data-indicator="known-party"]')).not.toBeNull();
    expect(c.querySelector("[data-indicator$=party]")).toBeNull();
    // no has_new_item on these rows → no marker
    expect(host.querySelector('[data-indicator="new-item"]')).toBeNull();
  });

  it("shows New item from has_new_item, with or without the party hint (D-003)", async () => {
    const rows = [
      row("a", { has_new_item: true, party_is_new: true }),
      row("b", { has_new_item: true }),
      row("c", { has_new_item: false, party_is_new: false }),
      row("d", { has_new_item: null }),
      row("e", { has_new_item: true, status: "bridged" }),
    ];
    act(() => {
      root.render(
        <QueryClientProvider client={new QueryClient()}>
          <ul>
            {rows.map((d) => (
              <InboxRow key={d.id} doc={d} selected={false} onSelect={() => {}} />
            ))}
          </ul>
        </QueryClientProvider>
      );
    });
    const marks = [...host.querySelectorAll("li")].map(
      (li) => li.querySelector('[data-indicator="new-item"]')?.textContent ?? null
    );
    expect(marks).toEqual(["New item", "New item", null, null, null]);
    expect(host.querySelector("li")?.textContent).toContain("new party · New item");
  });
});
