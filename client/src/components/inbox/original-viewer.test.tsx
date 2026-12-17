import { act } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { click, flush, host, mount, unmount } from "@/test/dom";

import type { DocumentOriginal } from "@/lib/api/types";

const getOriginalUrl = vi.fn();
vi.mock("@/lib/api/retention", () => ({
  getOriginalUrl: (...a: unknown[]) => getOriginalUrl(...a),
}));

const pdfLoads = vi.fn();
const pdfProps = vi.fn();
const pdfThrows = { on: false };
vi.mock("@/components/inbox/pdf-pages", () => {
  pdfLoads();
  return {
    default: (p: {
      url: string;
      page: number;
      zoom: number;
      rotate: number;
      onLoaded: (n: number) => void;
      onError: (error?: unknown) => void;
    }) => {
      pdfProps(p);
      if (pdfThrows.on) throw new Error("pdf.js blew up");
      return (
        <div data-testid="pdf">
          <button onClick={() => p.onLoaded(5)}>loaded</button>
          <button onClick={() => p.onError()}>pdf-error</button>
          <button onClick={() => p.onError({ status: 404, missing: true })}>
            pdf-missing
          </button>
          page {p.page} zoom {p.zoom} rot {p.rotate}
        </div>
      );
    },
  };
});

import { OriginalViewer } from "./original-viewer";

const ok = (content_type: string, extra = {}) => ({
  kind: "ok",
  url: "https://r2.example/file?sig=1",
  content_type,
  filename: "inv.pdf",
  byte_size: 10,
  expires_in: 300,
  ...extra,
});
const orig = (o: Partial<DocumentOriginal> = {}): DocumentOriginal => ({
  state: "stored",
  content_type: "application/pdf",
  byte_size: 10,
  retention_class: null,
  retain_until: null,
  deleted_at: null,
  ...o,
});

const renderViewer = (original = orig()) =>
  mount(<OriginalViewer companyId="c1" docId="d1" original={original} />);
const label = (l: string) =>
  host.querySelector<HTMLElement>(`[aria-label="${l}"]`);
const press = (l: string, n = 1) => async () => {
  for (let i = 0; i < n; i++) await click(label(l));
};
const text = () => host.textContent ?? "";
const btn = (t: string) =>
  [...host.querySelectorAll("button")].find((b) => b.textContent === t);

beforeEach(() => {
  getOriginalUrl.mockReset();
  pdfProps.mockClear();
});
afterEach(unmount);

describe("OriginalViewer", () => {
  it("imports the PDF module only when a PDF is rendered", async () => {
    expect(pdfLoads).not.toHaveBeenCalled();
    getOriginalUrl.mockResolvedValue(ok("image/png"));
    await renderViewer(orig({ content_type: "image/png" }));
    expect(host.querySelector("img")).not.toBeNull();
    expect(pdfLoads).not.toHaveBeenCalled();
    getOriginalUrl.mockResolvedValue(ok("application/pdf"));
    await renderViewer();
    await act(async () => flush());
    expect(host.querySelector('[data-testid="pdf"]')).not.toBeNull();
    expect(pdfLoads).toHaveBeenCalledTimes(1);
  });

  it("renders an image via <img> with no PDF controls", async () => {
    getOriginalUrl.mockResolvedValue(ok("image/jpeg"));
    await renderViewer(orig({ content_type: "image/jpeg" }));
    const img = host.querySelector("img")!;
    expect(img.getAttribute("src")).toBe("https://r2.example/file?sig=1");
    expect(label("Next page")).toBeNull();
    expect(host.querySelector('[data-testid="pdf"]')).toBeNull();
  });

  it("renders a PDF with page controls bounded by the page count", async () => {
    getOriginalUrl.mockResolvedValue(ok("application/pdf"));
    await renderViewer();
    expect(host.querySelector('[data-testid="pdf"]')).not.toBeNull();
    expect((label("Next page") as HTMLButtonElement).disabled).toBe(true);
    await click(btn("loaded"));
    expect(text()).toContain("Page 1 of 5");
    expect((label("Previous page") as HTMLButtonElement).disabled).toBe(true);
    await press("Next page", 4)();
    expect(text()).toContain("Page 5 of 5");
    expect((label("Next page") as HTMLButtonElement).disabled).toBe(true);
    await press("Previous page")();
    expect(text()).toContain("Page 4 of 5");
  });

  it("zooms in 25% steps between 50 and 300", async () => {
    getOriginalUrl.mockResolvedValue(ok("application/pdf"));
    await renderViewer();
    await press("Zoom out", 5)();
    expect(label("Zoom level")!.textContent).toBe("50%");
    expect((label("Zoom out") as HTMLButtonElement).disabled).toBe(true);
    await press("Zoom in", 10)();
    expect(label("Zoom level")!.textContent).toBe("300%");
    expect((label("Zoom in") as HTMLButtonElement).disabled).toBe(true);
  });

  it("rotates 90° clockwise and cycles back to 0", async () => {
    getOriginalUrl.mockResolvedValue(ok("application/pdf"));
    await renderViewer();
    const seen: number[] = [];
    for (let i = 0; i < 4; i++) {
      await click(label("Rotate"));
      seen.push(pdfProps.mock.lastCall![0].rotate);
    }
    expect(seen).toEqual([90, 180, 270, 0]);
  });

  it("opens the file in a new tab safely", async () => {
    getOriginalUrl.mockResolvedValue(ok("application/pdf"));
    await renderViewer();
    const a = label("Open in new tab")!;
    expect(a.getAttribute("href")).toBe("https://r2.example/file?sig=1");
    expect(a.getAttribute("target")).toBe("_blank");
    expect(a.getAttribute("rel")).toBe("noopener noreferrer");
  });

  it.each([
    ["not_available_here", "x", "Original isn't available in this environment."],
    ["no_original", "No original was kept for this document.", "No original was kept for this document."],
    ["original_deleted", "The original was deleted on 31 Mar 2035.", "The original was deleted on 31 Mar 2035."],
  ])("shows the %s state", async (kind, message, shown) => {
    getOriginalUrl.mockResolvedValue({ kind, message });
    await renderViewer();
    expect(text()).toContain(shown);
    expect(label("Zoom in")).toBeNull();
    expect(btn("Retry")).toBeUndefined();
  });

  it("storage_unavailable shows the load error and Retry refetches a fresh URL", async () => {
    getOriginalUrl.mockResolvedValueOnce({
      kind: "storage_unavailable",
      message: "later",
    });
    await renderViewer();
    expect(text()).toContain("Couldn't load the original.");
    getOriginalUrl.mockResolvedValueOnce(ok("application/pdf"));
    await click(btn("Retry"));
    expect(host.querySelector('[data-testid="pdf"]')).not.toBeNull();
    expect(getOriginalUrl).toHaveBeenCalledTimes(2);
  });

  it("a file load error offers Retry too", async () => {
    getOriginalUrl.mockResolvedValue(ok("application/pdf"));
    await renderViewer();
    await click(btn("pdf-error"));
    expect(text()).toContain("Couldn't load the original.");
    await click(btn("Retry"));
    expect(getOriginalUrl).toHaveBeenCalledTimes(2);
    expect(host.querySelector('[data-testid="pdf"]')).not.toBeNull();
  });

  it("a file the server no longer has says so, with no Retry", async () => {
    getOriginalUrl.mockResolvedValue(ok("application/pdf"));
    await renderViewer();
    await click(btn("pdf-missing"));
    expect(text()).toContain("The original file is no longer here.");
    expect(btn("Retry")).toBeUndefined();
    expect(label("Zoom in")).toBeNull();          // no controls for nothing
    expect(label("Open in new tab")).toBeNull();
    expect(host.querySelector('[data-testid="pdf"]')).toBeNull();
  });

  it("a throw inside the PDF renderer stays inside the viewer", async () => {
    getOriginalUrl.mockResolvedValue(ok("application/pdf"));
    const quiet = vi.spyOn(console, "error").mockImplementation(() => {});
    pdfThrows.on = true;
    try {
      await renderViewer();
      expect(text()).toContain("Couldn't load the original.");
      expect(label("Original controls")).not.toBeNull();
      pdfThrows.on = false;
      getOriginalUrl.mockResolvedValue(
        ok("application/pdf", { url: "https://r2.example/file?sig=2" })
      );
      await click(btn("Retry"));
      expect(host.querySelector('[data-testid="pdf"]')).not.toBeNull();
    } finally {
      pdfThrows.on = false;
      quiet.mockRestore();
    }
  });

  it("shows the retention line", async () => {
    getOriginalUrl.mockResolvedValue(ok("application/pdf"));
    await renderViewer(orig({ retention_class: "books", retain_until: "2035-03-31" }));
    expect(text()).toContain("Kept until 31 Mar 2035");
  });
  it("shows the short-class line", async () => {
    getOriginalUrl.mockResolvedValue(ok("application/pdf"));
    await renderViewer(orig({ retention_class: "short", retain_until: "2026-12-31" }));
    expect(text()).toContain("Deleted after 30 days if not used");
  });
});
