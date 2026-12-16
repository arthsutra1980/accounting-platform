"use client";

import { ArrowLeft, Eye, EyeOff } from "lucide-react";
import { useCallback, useEffect, useState } from "react";

import { Card, ErrorPanel, TableSkeleton } from "@/components/books/page-parts";
import {
  DetailPanel,
  type EditingContext,
} from "@/components/inbox/detail-panel";
import { InboxRow } from "@/components/inbox/inbox-row";
import { OriginalViewer } from "@/components/inbox/original-viewer";
import type { DocumentRow } from "@/lib/api/auth-types";
import { selectedDocument, splitByPane } from "@/lib/inbox";
import { useInboxDocuments } from "@/lib/inbox-queries";
import { useViewerPrefs } from "@/lib/store/viewer-prefs";
import { confirmDiscard } from "@/lib/unsaved-changes";
import { useIsLg } from "@/lib/use-is-lg";

const BAR_BTN =
  "inline-flex items-center gap-1.5 rounded-lg border border-border bg-surface px-2.5 py-1 text-[12.5px] font-semibold text-brand hover:bg-brand-tint";

export function InboxView({
  companyId,
  selectedId,
  onSelect,
  onPin,
  onDirtyChange,
  dirty,
  onFocusChange,
}: {
  companyId: string;
  selectedId: string | null;
  /** asks before leaving unsaved corrections; `current` is the shown row */
  onSelect: (id: string, current?: string | null) => void;
  /** set the selection outright (no guard: nothing is being edited) */
  onPin: (id: string | null) => void;
  onDirtyChange: (dirty: boolean) => void;
  /** the editor has unsaved corrections */
  dirty: boolean;
  /** Edit OCR opened/closed: the page hides its intro while true */
  onFocusChange?: (focused: boolean) => void;
}) {
  const { data, isLoading, refetch } = useInboxDocuments(companyId);
  // set while the selected document is in Edit OCR (focus mode)
  const [focus, setFocus] = useState<EditingContext | null>(null);
  const onEditingChange = useCallback(
    (editing: boolean, ctx?: EditingContext) => setFocus(editing ? (ctx ?? null) : null),
    []
  );
  const focused = focus !== null;
  useEffect(() => {
    onFocusChange?.(focused);
  }, [focused, onFocusChange]);

  const isLg = useIsLg();
  const hideOriginal = useViewerPrefs((s) => s.hideOriginal);
  const setHideOriginal = useViewerPrefs((s) => s.setHideOriginal);
  const [narrowOpen, setNarrowOpen] = useState(false);

  if (isLoading)
    return (
      <Card>
        <TableSkeleton rows={4} />
      </Card>
    );
  // a failed poll keeps the rows already on screen
  if (!data)
    return (
      <Card>
        <ErrorPanel what="your documents" onRetry={() => refetch()} />
      </Card>
    );

  const { pending, processed } = splitByPane(data);
  const selected = selectedDocument(data, selectedId);
  const rows = (docs: DocumentRow[]) => (
    <ul className="flex flex-col gap-1">
      {docs.map((d) => (
        <InboxRow
          key={d.id}
          doc={d}
          selected={d.id === selected?.id}
          onSelect={() => onSelect(d.id, selected?.id)}
        />
      ))}
    </ul>
  );

  const hasOriginal = !!focus && focus.original?.state !== undefined && focus.original.state !== "none";
  const showColumn = focused && hasOriginal && isLg && !hideOriginal;
  const viewer = selected && focus && hasOriginal && (
    <OriginalViewer
      companyId={companyId}
      docId={selected.id}
      original={focus.original}
      className="h-full"
    />
  );
  // Back goes through the same guard as the editor's own Back
  const back = () => {
    if (dirty && !confirmDiscard()) return;
    focus?.exit();
  };

  return (
    <div className="space-y-3">
      {focused && (
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-[var(--radius)] border border-border bg-surface px-3 py-2">
          <button type="button" className={BAR_BTN} onClick={back}>
            <ArrowLeft className="size-3.5" /> Back to inbox
          </button>
          {!hasOriginal ? (
            <span className="text-[12.5px] text-muted">
              No original was kept for this document.
            </span>
          ) : isLg ? (
            <button
              type="button"
              className={BAR_BTN}
              onClick={() => setHideOriginal(!hideOriginal)}
            >
              {hideOriginal ? (
                <>
                  <Eye className="size-3.5" /> Show original
                </>
              ) : (
                <>
                  <EyeOff className="size-3.5" /> Hide original
                </>
              )}
            </button>
          ) : null}
        </div>
      )}
      <div
        className={
          !focused
            ? "grid items-start gap-4 lg:grid-cols-[minmax(300px,0.92fr)_minmax(330px,1.08fr)]"
            : showColumn
              ? "grid items-start gap-4 lg:grid-cols-[minmax(0,1.1fr)_minmax(420px,0.9fr)]"
              : "grid items-start gap-4"
        }
      >
        <div className={focused ? "hidden" : "min-w-0 space-y-6"}>
          <section aria-labelledby="inbox-pending">
            <PaneHeading id="inbox-pending">
              Pending uploads
              {pending.length > 0 && (
                <span className="ml-2 rounded-full bg-warning-bg px-2.5 py-0.5 align-middle font-sans text-[11.5px] font-semibold text-warning-fg">
                  {pending.length}
                </span>
              )}
            </PaneHeading>
            {pending.length > 0 ? (
              rows(pending)
            ) : (
              <EmptyHint>
                No pending uploads. Upload an invoice (PDF, PNG or JPEG) to get
                started.
              </EmptyHint>
            )}
          </section>
          <section aria-labelledby="inbox-processed">
            <PaneHeading id="inbox-processed">
              Processed ({processed.length})
            </PaneHeading>
            {processed.length > 0 ? (
              rows(processed)
            ) : (
              <EmptyHint>None yet.</EmptyHint>
            )}
          </section>
        </div>
        {showColumn ? (
          <div
            className="sticky top-16 h-[calc(100dvh-5rem)] min-w-0"
            data-testid="original-column"
          >
            {viewer}
          </div>
        ) : null}
        <section aria-labelledby="inbox-detail" className="min-w-0">
          {focused ? null : <PaneHeading id="inbox-detail">Lifecycle</PaneHeading>}
          {focused && hasOriginal && !isLg ? (
            <div className="mb-3" data-testid="original-narrow">
              <button
                type="button"
                className={BAR_BTN}
                aria-expanded={narrowOpen}
                onClick={() => setNarrowOpen((o) => !o)}
              >
                {narrowOpen ? (
                  <>
                    <EyeOff className="size-3.5" /> Hide original
                  </>
                ) : (
                  <>
                    <Eye className="size-3.5" /> Show original
                  </>
                )}
              </button>
              {narrowOpen && <div className="mt-2 h-[70dvh]">{viewer}</div>}
            </div>
          ) : null}
          {selected ? (
            <DetailPanel
              key={selected.id}
              companyId={companyId}
              doc={selected}
              onDirtyChange={onDirtyChange}
              onEditingChange={onEditingChange}
              onOpenDocument={(id) => onSelect(id, selected.id)}
              onPin={() => onPin(selected.id)}
              onDiscarded={() => onPin(null)}
            />
          ) : (
            <EmptyHint>Nothing to show yet.</EmptyHint>
          )}
        </section>
      </div>
    </div>
  );
}

export function PaneHeading({
  id,
  children,
}: {
  id: string;
  children: React.ReactNode;
}) {
  return (
    <h2 id={id} className="mb-2.5 font-display text-[18px] font-semibold">
      {children}
    </h2>
  );
}

function EmptyHint({ children }: { children: React.ReactNode }) {
  return (
    <p className="rounded-[var(--radius)] border border-dashed border-border bg-surface-2 p-6 text-center text-[13px] text-muted">
      {children}
    </p>
  );
}
