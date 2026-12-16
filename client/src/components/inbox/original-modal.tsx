"use client";

import { X } from "lucide-react";
import { useEffect } from "react";

import { OriginalViewer } from "@/components/inbox/original-viewer";
import type { DocumentOriginal } from "@/lib/api/types";

/**
 * The original in a large modal (plan 0021 FE4). Render it as a SIBLING of any
 * other dialog, never inside one (conventions 2026-12-09: Escape and backdrop
 * clicks would close both). Escape or a backdrop click closes it.
 */
export function OriginalModal({
  companyId,
  docId,
  filename,
  original,
  onClose,
}: {
  companyId: string | null;
  docId: string;
  filename: string;
  original?: DocumentOriginal;
  onClose: () => void;
}) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [onClose]);
  return (
    <div
      className="fixed inset-0 z-[60] grid place-items-center bg-black/40 p-3"
      onMouseDown={onClose}
      role="dialog"
      aria-modal="true"
      aria-label={`Original of ${filename}`}
    >
      <div
        className="flex h-[90dvh] w-[92vw] flex-col gap-2 rounded-[var(--radius)] bg-canvas p-3 shadow-xl"
        onMouseDown={(e) => e.stopPropagation()}
      >
        <div className="flex items-center justify-between gap-2">
          <h3 className="min-w-0 truncate font-display text-[15px] font-semibold">
            {filename}
          </h3>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close"
            autoFocus
            className="inline-flex size-7 items-center justify-center rounded-md text-muted hover:bg-surface-muted hover:text-fg"
          >
            <X className="size-4" />
          </button>
        </div>
        <OriginalViewer
          companyId={companyId}
          docId={docId}
          original={original}
          className="min-h-0 flex-1"
        />
      </div>
    </div>
  );
}
