import { afterEach, describe, expect, it, vi } from "vitest";

import { mount, unmount } from "@/test/dom";

// react-pdf is replaced: these tests pin the props PdfPages hands it.
const documentProps = vi.fn();
const pageProps = vi.fn();
vi.mock("react-pdf", () => ({
  pdfjs: { GlobalWorkerOptions: {} },
  Document: (p: { children?: React.ReactNode }) => {
    documentProps(p);
    return <div data-testid="doc">{p.children}</div>;
  },
  Page: (p: unknown) => {
    pageProps(p);
    return null;
  },
}));

import PdfPages from "./pdf-pages";

// jsdom has no ResizeObserver; PdfPages only uses it to measure its width
globalThis.ResizeObserver ??= class {
  observe() {}
  unobserve() {}
  disconnect() {}
} as unknown as typeof ResizeObserver;

afterEach(() => {
  unmount();
  vi.clearAllMocks();
});

describe("PdfPages", () => {
  it("turns react-pdf's Suspense mode off so a failed load can't reach the route's error boundary", async () => {
    const onError = vi.fn();
    await mount(
      <PdfPages
        url="/api/v1/originals/t"
        page={1}
        zoom={100}
        rotate={0}
        onLoaded={() => {}}
        onError={onError}
      />
    );
    const doc = documentProps.mock.calls.at(-1)![0];
    expect(doc.suspense).toBe(false);
    expect(doc.onLoadError).toBe(onError);
    expect(doc.onSourceError).toBe(onError);
    expect(doc.error).toBeNull();
    // the error object pdf.js reports reaches onError as-is (404 → "missing")
    doc.onLoadError({ status: 404, missing: true });
    expect(onError).toHaveBeenCalledWith({ status: 404, missing: true });
  });
});
