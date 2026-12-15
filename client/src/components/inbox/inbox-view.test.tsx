/** Plan 0021 FE3: Edit OCR as a focus mode (list hidden, original beside the form). */
import { act, useState } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { InboxView } from "./inbox-view";
import * as api from "@/lib/api";
import * as auth from "@/lib/api/auth";
import type { DocumentRow } from "@/lib/api/auth-types";
import type { DocumentOriginal } from "@/lib/api/types";
import { useViewerPrefs } from "@/lib/store/viewer-prefs";
import { DISCARD_PROMPT, useGuardedSelection } from "@/lib/unsaved-changes";
import { documentDetail, storedInvoice } from "@/test/fixtures/inbox";
import { $, button, click, flush, host, mount, unmount } from "@/test/dom";

// Node's own (flag-less) localStorage shadows jsdom's: give the persisted store a real one
const mem = vi.hoisted(() => {
  const m = new Map<string, string>();
  Object.defineProperty(globalThis, "localStorage", {
    configurable: true,
    value: {
      getItem: (k: string) => m.get(k) ?? null,
      setItem: (k: string, v: string) => void m.set(k, v),
      removeItem: (k: string) => void m.delete(k),
      clear: () => m.clear(),
    },
  });
  return m;
});

vi.mock("@/lib/api", async (original) => ({
  ...(await original<typeof import("@/lib/api")>()),
  getDocument: vi.fn(),
  putExtraction: vi.fn(),
  recompute: vi.fn(),
}));
vi.mock("@/lib/api/auth", async (original) => ({
  ...(await original<typeof import("@/lib/api/auth")>()),
  listDocuments: vi.fn(),
}));
vi.mock("@/lib/auth/auth-context", () => ({
  useAuth: () => ({
    activeCompany: { id: "c1", name: "Co", role: "org_admin" },
    activeOrg: null,
  }),
}));
vi.mock("@/components/inbox/original-viewer", () => ({
  OriginalViewer: (p: { docId: string }) => (
    <div data-testid="viewer">viewer {p.docId}</div>
  ),
}));

const STORED: DocumentOriginal = {
  state: "stored",
  content_type: "application/pdf",
  byte_size: 1,
  retention_class: null,
  retain_until: null,
  deleted_at: null,
};
const NONE: DocumentOriginal = { ...STORED, state: "none", content_type: null };

const detail = (id: string, original?: DocumentOriginal) =>
  documentDetail({
    id,
    filename: `${id}.pdf`,
    extraction: { invoices: [storedInvoice()] },
    original,
  });

let lg = true;
function stubMatchMedia() {
  window.matchMedia = ((q: string) => ({
    matches: lg,
    media: q,
    addEventListener: () => {},
    removeEventListener: () => {},
  })) as unknown as typeof window.matchMedia;
}

let focusEvents: boolean[] = [];
function Harness() {
  const g = useGuardedSelection("c1");
  const [, force] = useState(0);
  void force;
  return (
    <InboxView
      companyId="c1"
      selectedId={g.selectedId}
      onSelect={g.select}
      onPin={g.setSelectedId}
      onDirtyChange={g.setDirty}
      dirty={g.dirty}
      onFocusChange={(f) => focusEvents.push(f)}
    />
  );
}

async function open(original: DocumentOriginal | "absent" = STORED) {
  const d1 = detail("d1", original === "absent" ? undefined : original);
  vi.mocked(auth.listDocuments).mockResolvedValue([
    d1 as unknown as DocumentRow,
    detail("d2") as unknown as DocumentRow,
  ]);
  vi.mocked(api.getDocument).mockImplementation(async (id) =>
    id === "d1" ? d1 : detail("d2")
  );
  await mount(<Harness />);
}
const edit = () => click(button("✎ Edit OCR"));
const listVisible = () => {
  const sec = $("[aria-labelledby=inbox-pending]");
  return !!sec && !sec.parentElement!.classList.contains("hidden");
};

beforeEach(() => {
  lg = true;
  stubMatchMedia();
  focusEvents = [];
  mem.clear();
  useViewerPrefs.setState({ hideOriginal: false });
});
afterEach(unmount);

describe("Edit OCR focus mode", () => {
  it("hides the list and shows the original beside the form", async () => {
    await open();
    expect(listVisible()).toBe(true);
    expect($('[data-testid="viewer"]')).toBeNull();
    await edit();
    expect(listVisible()).toBe(false);
    expect($('[data-testid="original-column"]')?.textContent).toContain("viewer d1");
    expect($('[name="party_name"]')).not.toBeNull();
    expect(button("Back to inbox")).toBeDefined();
    expect(button("Hide original")).toBeDefined();
    expect(focusEvents.at(-1)).toBe(true);
  });

  it("Back returns to the two-column inbox with the selection kept", async () => {
    await open();
    await edit();
    await click(button("Back to inbox"));
    expect(listVisible()).toBe(true);
    expect($('[name="party_name"]')).toBeNull();
    expect($('[data-testid="viewer"]')).toBeNull();
    expect(button("✎ Edit OCR")).toBeDefined(); // still d1
    expect(focusEvents.at(-1)).toBe(false);
  });

  it("Back with unsaved changes asks first", async () => {
    await open();
    await edit();
    const el = $<HTMLInputElement>('[name="party_name"]')!;
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!.call(
      el,
      "Changed Ltd"
    );
    act(() => {
      el.dispatchEvent(new Event("input", { bubbles: true }));
    });
    await flush();
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(false);
    await click(button("Back to inbox"));
    expect(confirm).toHaveBeenCalledWith(DISCARD_PROMPT);
    expect($('[name="party_name"]')).not.toBeNull(); // still editing
    confirm.mockReturnValue(true);
    await click(button("Back to inbox"));
    expect($('[name="party_name"]')).toBeNull();
    confirm.mockRestore();
  });

  it("Hide / Show original toggles the column and is remembered", async () => {
    await open();
    await edit();
    await click(button("Hide original"));
    expect($('[data-testid="original-column"]')).toBeNull();
    expect(button("Show original")).toBeDefined();
    expect(useViewerPrefs.getState().hideOriginal).toBe(true);
    expect(localStorage.getItem("lf_viewer_prefs")).toContain('"hideOriginal":true');
    await click(button("Show original"));
    expect($('[data-testid="original-column"]')).not.toBeNull();
    expect(useViewerPrefs.getState().hideOriginal).toBe(false);
  });

  it("starts hidden when the choice was remembered", async () => {
    useViewerPrefs.setState({ hideOriginal: true });
    await open();
    await edit();
    expect($('[data-testid="original-column"]')).toBeNull();
    expect(button("Show original")).toBeDefined();
  });

  it("narrow screens get a toggle above the form, not a column", async () => {
    lg = false;
    stubMatchMedia();
    await open();
    await edit();
    expect($('[data-testid="original-column"]')).toBeNull();
    expect($('[data-testid="viewer"]')).toBeNull(); // collapsed by default
    const toggle = $('[data-testid="original-narrow"] button')!;
    expect(toggle.textContent).toContain("Show original");
    await click(toggle as HTMLElement);
    expect($('[data-testid="viewer"]')?.textContent).toContain("viewer d1");
    expect(button("Back to inbox")).toBeDefined();
    expect($('[name="party_name"]')).not.toBeNull();
  });

  it("without an original, says so and shows no viewer", async () => {
    await open(NONE);
    await edit();
    expect(host.textContent).toContain("No original was kept for this document.");
    expect($('[data-testid="viewer"]')).toBeNull();
    expect(button("Hide original")).toBeUndefined();
    expect(listVisible()).toBe(false);
  });

  it("treats a payload without `original` as none", async () => {
    await open("absent");
    await edit();
    expect(host.textContent).toContain("No original was kept for this document.");
  });
});
