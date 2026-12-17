"use client";

/**
 * The PDF renderer (react-pdf / pdf.js). Only ever loaded through
 * `next/dynamic` from `OriginalViewer`, so ~1 MB of pdf.js stays off every
 * page that doesn't open a viewer (ADR-0042). One page at a time; no text or
 * annotation layers — it is a picture of the paper.
 *
 * `suspense={false}` on both: react-pdf 11 defaults to Suspense mode, where a
 * failed load is reported to `onLoadError` AND thrown to the nearest error
 * boundary — the route's — so a missing file blanked the whole page (plan
 * 0022, prod 2026-12-17). Off, a failure only reaches `onError`.
 */
import { useEffect, useRef, useState } from "react";
import { Document, Page, pdfjs } from "react-pdf";

pdfjs.GlobalWorkerOptions.workerSrc = new URL(
  "pdfjs-dist/build/pdf.worker.min.mjs",
  import.meta.url
).toString();

export default function PdfPages({
  url,
  page,
  zoom,
  rotate,
  onLoaded,
  onError,
}: {
  url: string;
  /** 1-based */
  page: number;
  /** percent; 100 = fit the width */
  zoom: number;
  rotate: number;
  onLoaded: (numPages: number) => void;
  /** the pdf.js error, when there is one (a 404 carries `status: 404`) */
  onError: (error?: unknown) => void;
}) {
  const box = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(0);
  useEffect(() => {
    const el = box.current;
    if (!el) return;
    const measure = () => setWidth(el.clientWidth);
    measure();
    const ro = new ResizeObserver(measure);
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  return (
    <div ref={box} className="w-full">
      <Document
        file={url}
        onLoadSuccess={(d) => onLoaded(d.numPages)}
        onLoadError={onError}
        onSourceError={onError}
        loading={null}
        error={null}
        suspense={false}
      >
        {width > 0 && (
          <Page
            pageNumber={page}
            width={Math.max(1, Math.round((width * zoom) / 100))}
            rotate={rotate}
            renderTextLayer={false}
            renderAnnotationLayer={false}
            onLoadError={onError}
            onRenderError={onError}
            loading={null}
            error={null}
            suspense={false}
          />
        )}
      </Document>
    </div>
  );
}
