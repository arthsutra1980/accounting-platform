"use client";

import Link from "next/link";
import { useMemo, useState, useSyncExternalStore } from "react";
import { Plus, Sparkles } from "lucide-react";
import { toast } from "sonner";

import {
  EmptyPanel,
  NoCompany,
  Card,
} from "@/components/books/page-parts";
import { InboxView, PaneHeading } from "@/components/inbox/inbox-view";
import { StorageBanner } from "@/components/inbox/storage-banner";
import { UploadButton } from "@/components/inbox/upload-button";
import { ExportMenu } from "@/components/invoices/export-menu";
import { InvoiceTable } from "@/components/invoices/invoice-table";
import { buttonClasses, Kbd } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { useAuth } from "@/lib/auth/auth-context";
import { SAMPLE_INVOICES } from "@/lib/sample-data";
import { useCompanyStorage } from "@/lib/storage-queries";
import { useGuardedSelection } from "@/lib/unsaved-changes";
import { useBatch } from "@/lib/store/batch";

export default function DocumentInboxPage() {
  const { activeCompany } = useAuth();
  const companyId = activeCompany?.id ?? null;
  const { blocked } = useCompanyStorage(companyId);
  // the in-panel OCR editor guards picking another document while unsaved
  const { selectedId, setSelectedId, select, dirty, setDirty } =
    useGuardedSelection(companyId);
  // plan 0021: Edit OCR is a focus mode — the page chrome steps aside
  const [focused, setFocused] = useState(false);

  return (
    <div className="space-y-6">
      {!focused && (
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
            disabled={!companyId || blocked}
            // don't pull the panel away from unsaved corrections
            onQueued={(id) => {
              if (!dirty) setSelectedId(id);
            }}
          />
        </div>
      </div>
      )}

      {!focused && <StorageBanner companyId={companyId} />}

      {companyId ? (
        <InboxView
          companyId={companyId}
          selectedId={selectedId}
          onSelect={select}
          onPin={setSelectedId}
          onDirtyChange={setDirty}
          dirty={dirty}
          onFocusChange={setFocused}
        />
      ) : (
        <Card>
          <NoCompany />
        </Card>
      )}

      {!focused && <SessionDocuments />}
    </div>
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
