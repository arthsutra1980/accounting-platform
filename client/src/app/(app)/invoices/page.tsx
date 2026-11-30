"use client";

import Link from "next/link";
import { useMemo, useState, useSyncExternalStore } from "react";
import { Plus, Sparkles } from "lucide-react";
import { toast } from "sonner";

import {
  EmptyPanel,
  ErrorPanel,
  NoCompany,
  TableSkeleton,
  Card,
} from "@/components/books/page-parts";
import { DetailPanel } from "@/components/inbox/detail-panel";
import { InboxRow } from "@/components/inbox/inbox-row";
import { UploadButton } from "@/components/inbox/upload-button";
import { ExportMenu } from "@/components/invoices/export-menu";
import { InvoiceTable } from "@/components/invoices/invoice-table";
import { buttonClasses, Kbd } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import type { DocumentRow } from "@/lib/api/auth-types";
import { useAuth } from "@/lib/auth/auth-context";
import { selectedDocument, splitByPane } from "@/lib/inbox";
import { useInboxDocuments } from "@/lib/inbox-queries";
import { SAMPLE_INVOICES } from "@/lib/sample-data";
import { useGuardedSelection } from "@/lib/unsaved-changes";
import { useBatch } from "@/lib/store/batch";

export default function DocumentInboxPage() {
  const { activeCompany } = useAuth();
  const companyId = activeCompany?.id ?? null;
  // the in-panel OCR editor guards picking another document while unsaved
  const { selectedId, setSelectedId, select, dirty, setDirty } =
    useGuardedSelection();

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="font-display text-[25px] font-semibold leading-tight">
            Document inbox
          </h1>
          <p className="mt-1 max-w-[74ch] text-[14.5px] text-muted">
            Invoices for{" "}
            <b className="text-fg">{activeCompany?.name ?? "this company"}</b>.
            AI reads each one. You review it before anything is booked.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Link href="/invoices/new" className={buttonClasses("outline")}>
            <Plus className="size-4" /> New document
            <Kbd>s</Kbd>
          </Link>
          <UploadButton
            disabled={!companyId}
            // don't pull the panel away from unsaved corrections
            onQueued={(id) => {
              if (!dirty) setSelectedId(id);
            }}
          />
        </div>
      </div>

      {companyId ? (
        <Inbox
          companyId={companyId}
          selectedId={selectedId}
          onSelect={select}
          onPin={setSelectedId}
          onDirtyChange={setDirty}
        />
      ) : (
        <Card>
          <NoCompany />
        </Card>
      )}

      <SessionDocuments />
    </div>
  );
}

function Inbox({
  companyId,
  selectedId,
  onSelect,
  onPin,
  onDirtyChange,
}: {
  companyId: string;
  selectedId: string | null;
  /** asks before leaving unsaved corrections; `current` is the shown row */
  onSelect: (id: string, current?: string | null) => void;
  /** set the selection outright (no guard: nothing is being edited) */
  onPin: (id: string | null) => void;
  onDirtyChange: (dirty: boolean) => void;
}) {
  const { data, isLoading, refetch } = useInboxDocuments(companyId);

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
          companyId={companyId}
          doc={d}
          selected={d.id === selected?.id}
          onSelect={() => onSelect(d.id, selected?.id)}
        />
      ))}
    </ul>
  );

  return (
    <div className="grid items-start gap-4 lg:grid-cols-[minmax(300px,0.92fr)_minmax(330px,1.08fr)]">
      <div className="min-w-0 space-y-6">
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
      <section aria-labelledby="inbox-detail" className="min-w-0">
        <PaneHeading id="inbox-detail">Lifecycle</PaneHeading>
        {selected ? (
          <DetailPanel
            key={selected.id}
            companyId={companyId}
            doc={selected}
            onDirtyChange={onDirtyChange}
            onOpenDocument={(id) => onSelect(id, selected.id)}
            onPin={() => onPin(selected.id)}
            onDiscarded={() => onPin(null)}
          />
        ) : (
          <EmptyHint>Nothing to show yet.</EmptyHint>
        )}
      </section>
    </div>
  );
}

function PaneHeading({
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

const noSubscription = () => () => {};

/**
 * Hand-entered and sample invoices live only in this browser session, not in
 * GET /documents, so they keep their own list. Hidden while there are none.
 */
function SessionDocuments() {
  const items = useBatch((s) => s.items);
  const clear = useBatch((s) => s.clear);
  const add = useBatch((s) => s.add);
  const [q, setQ] = useState("");
  // the batch rehydrates from sessionStorage: render it on the client only
  const mounted = useSyncExternalStore(
    noSubscription,
    () => true,
    () => false
  );

  const filtered = useMemo(() => {
    const needle = q.trim().toLowerCase();
    if (!needle) return items;
    return items.filter(
      (i) =>
        i.invoice.invoice_number.toLowerCase().includes(needle) ||
        i.invoice.party_name.toLowerCase().includes(needle) ||
        i.invoice.source_file.toLowerCase().includes(needle)
    );
  }, [items, q]);

  function loadSample() {
    clear();
    add(SAMPLE_INVOICES);
    toast.success(`Loaded ${SAMPLE_INVOICES.length} sample documents`);
  }

  if (!mounted) return <Skeleton className="h-9 w-48" />;
  if (items.length === 0)
    return (
      <button
        onClick={loadSample}
        className="inline-flex items-center gap-1.5 text-[13px] text-muted hover:text-brand"
      >
        <Sparkles className="size-3.5" /> Load offline sample data
      </button>
    );

  return (
    <section aria-labelledby="inbox-session">
      <div className="mb-2.5 flex flex-wrap items-center justify-between gap-2">
        <PaneHeading id="inbox-session">
          This session ({items.length})
        </PaneHeading>
        <ExportMenu invoices={items.map((i) => i.invoice)} />
      </div>
      <Card>
        <div className="flex items-center gap-3 border-b border-border p-4">
          <Input
            placeholder="Search by number or party"
            value={q}
            onChange={(e) => setQ(e.target.value)}
          />
          <button
            onClick={clear}
            className="shrink-0 text-sm text-muted hover:text-danger-fg"
          >
            Clear session
          </button>
        </div>
        {filtered.length === 0 ? (
          <EmptyPanel icon={Sparkles} title={`No documents match “${q}”.`} />
        ) : (
          <InvoiceTable items={filtered} />
        )}
      </Card>
    </section>
  );
}
