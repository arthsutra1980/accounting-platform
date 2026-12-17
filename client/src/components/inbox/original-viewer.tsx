"use client";

import {
  ChevronLeft,
  ChevronRight,
  ExternalLink,
  RotateCw,
  ZoomIn,
  ZoomOut,
} from "lucide-react";
import dynamic from "next/dynamic";
import { Component, useState, type ReactNode } from "react";

import { Skeleton } from "@/components/ui/skeleton";
import type { DocumentOriginal } from "@/lib/api/types";
import { useOriginalUrl } from "@/lib/inbox-queries";
import { formatLongDate } from "@/lib/retention";

// react-pdf / pdf.js load only when a PDF is actually shown
const PdfPages = dynamic(() => import("@/components/inbox/pdf-pages"), {
  ssr: false,
  loading: () => <Skeleton className="h-[60vh] w-full" />,
});

export const ZOOM_MIN = 50;
export const ZOOM_MAX = 300;
export const ZOOM_STEP = 25;

const BTN =
  "inline-flex h-7 min-w-7 items-center justify-center gap-1 rounded-md border border-border bg-surface px-1.5 text-[12px] font-semibold text-fg hover:bg-surface-muted disabled:pointer-events-none disabled:opacity-40";

/** A pdf.js load error for a file the server no longer has (404). */
function isMissingFile(error: unknown): boolean {
  if (!error || typeof error !== "object") return false;
  const e = error as { status?: unknown; missing?: unknown };
  return e.status === 404 || e.missing === true;
}

/**
 * Keeps any throw from the PDF renderer inside the viewer: without it a
 * pdf.js failure reaches the route's error boundary and replaces the page.
 * Keyed by URL, so Retry (a fresh URL) starts clean.
 */
class PdfBoundary extends Component<
  { onError: (error: unknown) => void; children: ReactNode },
  { crashed: boolean }
> {
  state = { crashed: false };
  static getDerivedStateFromError() {
    return { crashed: true };
  }
  componentDidCatch(error: unknown) {
    this.props.onError(error);
  }
  render() {
    return this.state.crashed ? null : this.props.children;
  }
}

/** The muted retention line under the file, when it is known. */
function keptNote(o: DocumentOriginal | undefined): string | null {
  if (!o) return null;
  if (o.retention_class === "short") return "Deleted after 30 days if not used";
  if (o.retention_class === "books" && o.retain_until)
    return `Kept until ${formatLongDate(o.retain_until)}`;
  return null;
}

/**
 * The uploaded original beside the edit form, or in the header modal
 * (plan 0021, ADR-0042). Images via <img>, PDFs one page at a time. Controls
 * are page prev/next, zoom, rotate and open-in-new-tab — nothing else.
 */
export function OriginalViewer({
  companyId,
  docId,
  original,
  className,
}: {
  companyId: string | null;
  docId: string;
  original?: DocumentOriginal;
  className?: string;
}) {
  const q = useOriginalUrl(companyId, docId);
  const [page, setPage] = useState(1);
  const [numPages, setNumPages] = useState(0);
  const [zoom, setZoom] = useState(100);
  const [rotate, setRotate] = useState(0);
  // null = fine; "missing" = the link answered 404 (file gone from storage)
  const [failed, setFailed] = useState<null | "generic" | "missing">(null);
  const fail = (error?: unknown) =>
    setFailed(isMissingFile(error) ? "missing" : "generic");

  const res = q.data;
  const ok = res?.kind === "ok" ? res : null;
  const contentType = ok?.content_type ?? original?.content_type ?? "";
  const isPdf = contentType === "application/pdf";
  const note = keptNote(original);

  const retry = () => {
    setFailed(null);
    void q.refetch();
  };

  let body: React.ReactNode;
  if (q.isLoading || (q.isFetching && !res && !q.isError)) {
    body = <Skeleton className="h-[60vh] w-full" />;
  } else if (failed === "missing") {
    body = <Message text="The original file is no longer here." />;
  } else if (q.isError || (!ok && res?.kind === "storage_unavailable") || failed) {
    body = (
      <Message
        text="Couldn't load the original."
        onRetry={retry}
        busy={q.isFetching}
      />
    );
  } else if (res && res.kind !== "ok") {
    body = (
      <Message
        text={
          res.kind === "not_available_here"
            ? "Original isn't available in this environment."
            : res.message
        }
      />
    );
  } else if (ok && isPdf) {
    body = (
      <PdfBoundary key={ok.url} onError={fail}>
        <PdfPages
          url={ok.url}
          page={page}
          zoom={zoom}
          rotate={rotate}
          onLoaded={setNumPages}
          onError={fail}
        />
      </PdfBoundary>
    );
  } else if (ok) {
    body = (
      <div className="flex min-h-full w-full items-start justify-center overflow-visible p-2">
        {/* eslint-disable-next-line @next/next/no-img-element -- a presigned URL on another host */}
        <img
          src={ok.url}
          alt={`Original of ${ok.filename}`}
          onError={() => fail()}
          style={{
            width: `${zoom}%`,
            maxWidth: "none",
            transform: `rotate(${rotate}deg)`,
          }}
        />
      </div>
    );
  }

  return (
    <div
      className={`flex min-h-0 flex-col rounded-[var(--radius)] border border-border bg-surface ${className ?? ""}`}
    >
      <div
        className="flex flex-wrap items-center gap-1.5 border-b border-border p-2"
        role="toolbar"
        aria-label="Original controls"
      >
        {ok && !failed && isPdf && (
          <>
            <button
              type="button"
              className={BTN}
              aria-label="Previous page"
              disabled={page <= 1}
              onClick={() => setPage((p) => Math.max(1, p - 1))}
            >
              <ChevronLeft size={14} />
            </button>
            <span className="min-w-[78px] text-center text-[12px] tabular-nums text-muted">
              {numPages > 0 ? `Page ${page} of ${numPages}` : "Page …"}
            </span>
            <button
              type="button"
              className={BTN}
              aria-label="Next page"
              disabled={numPages === 0 || page >= numPages}
              onClick={() => setPage((p) => Math.min(numPages, p + 1))}
            >
              <ChevronRight size={14} />
            </button>
          </>
        )}
        {ok && !failed && (
          <>
            <span className="mx-1 h-4 w-px bg-border" aria-hidden />
            <button
              type="button"
              className={BTN}
              aria-label="Zoom out"
              disabled={zoom <= ZOOM_MIN}
              onClick={() => setZoom((z) => Math.max(ZOOM_MIN, z - ZOOM_STEP))}
            >
              <ZoomOut size={14} />
            </button>
            <span
              className="min-w-[40px] text-center text-[12px] tabular-nums text-muted"
              aria-label="Zoom level"
            >
              {zoom}%
            </span>
            <button
              type="button"
              className={BTN}
              aria-label="Zoom in"
              disabled={zoom >= ZOOM_MAX}
              onClick={() => setZoom((z) => Math.min(ZOOM_MAX, z + ZOOM_STEP))}
            >
              <ZoomIn size={14} />
            </button>
            <button
              type="button"
              className={BTN}
              aria-label="Rotate"
              onClick={() => setRotate((r) => (r + 90) % 360)}
            >
              <RotateCw size={14} />
            </button>
            <a
              className={`${BTN} ml-auto no-underline`}
              href={ok.url}
              target="_blank"
              rel="noopener noreferrer"
              aria-label="Open in new tab"
            >
              <ExternalLink size={14} />
            </a>
          </>
        )}
      </div>
      <div className="min-h-0 flex-1 overflow-auto p-2">{body}</div>
      {note && (
        <p className="border-t border-border px-3 py-1.5 text-[11.5px] text-muted">
          {note}
        </p>
      )}
    </div>
  );
}

function Message({
  text,
  onRetry,
  busy,
}: {
  text: string;
  onRetry?: () => void;
  busy?: boolean;
}) {
  return (
    <div
      role="status"
      className="flex flex-col items-center gap-2 px-4 py-10 text-center text-[13px] text-muted"
    >
      <p>{text}</p>
      {onRetry && (
        <button type="button" className={BTN} onClick={onRetry} disabled={busy}>
          Retry
        </button>
      )}
    </div>
  );
}
