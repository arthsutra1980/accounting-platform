import { act, useEffect } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { useGuardedSelection } from "./unsaved-changes";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT =
  true;

let root: Root;
let host: HTMLDivElement;
const probe: { api?: ReturnType<typeof useGuardedSelection> } = {};

function Probe({ company = "c1" }: { company?: string }) {
  const api = useGuardedSelection(company);
  useEffect(() => {
    probe.api = api;
  });
  return (
    <a href="/books" id="away">
      away
    </a>
  );
}

beforeEach(() => {
  host = document.createElement("div");
  document.body.appendChild(host);
  root = createRoot(host);
  act(() => root.render(<Probe />));
});

afterEach(() => {
  act(() => root.unmount());
  host.remove();
  vi.restoreAllMocks();
});

const api = new Proxy({} as ReturnType<typeof useGuardedSelection>, {
  get: (_, key) => probe.api![key as keyof typeof probe.api],
});

describe("useGuardedSelection", () => {
  it("switches documents freely while nothing is unsaved", () => {
    const confirm = vi.spyOn(window, "confirm");
    act(() => api.select("a"));
    act(() => api.select("b"));
    expect(api.selectedId).toBe("b");
    expect(confirm).not.toHaveBeenCalled();
  });

  it("asks before picking another row over unsaved changes", () => {
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(false);
    act(() => api.select("a"));
    act(() => api.setDirty(true));
    act(() => api.select("b"));
    expect(confirm.mock.calls[0][0]).toMatch(/^Discard changes\?/);
    expect(api.selectedId).toBe("a");
    confirm.mockReturnValue(true);
    act(() => api.select("b"));
    expect(api.selectedId).toBe("b");
    expect(api.dirty).toBe(false);
  });

  it("drops the selection when the company changes (D-013)", () => {
    act(() => api.select("a"));
    act(() => api.setDirty(true));
    act(() => root.render(<Probe company="c2" />));
    expect(api.selectedId).toBeNull();
    expect(api.dirty).toBe(false);
  });

  it("guards page leave: beforeunload and in-app links", () => {
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(false);
    act(() => api.setDirty(true));
    const unload = new Event("beforeunload", { cancelable: true });
    window.dispatchEvent(unload);
    expect(unload.defaultPrevented).toBe(true);
    const click = new MouseEvent("click", { bubbles: true, cancelable: true });
    host.querySelector("#away")!.dispatchEvent(click);
    expect(confirm).toHaveBeenCalled();
    expect(click.defaultPrevented).toBe(true);

    act(() => api.setDirty(false));
    const after = new Event("beforeunload", { cancelable: true });
    window.dispatchEvent(after);
    expect(after.defaultPrevented).toBe(false);
  });
});
