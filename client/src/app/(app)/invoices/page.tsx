"use client";

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { FileText, Inbox, Plus, Sparkles, Upload } from "lucide-react";
import { toast } from "sonner";

import {
  BridgeButton,
  BridgeOutcomePanel,
  useBridgeAction,
} from "@/components/books/bridge-action";
import { ExportMenu } from "@/components/invoices/export-menu";
import { InvoiceTable } from "@/components/invoices/invoice-table";
import { buttonClasses, Kbd } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import * as auth from "@/lib/api/auth";
import type { DocumentRow } from "@/lib/api/auth-types";
import { useAuth } from "@/lib/auth/auth-context";
import { SAMPLE_INVOICES } from "@/lib/sample-data";
import { useBatch } from "@/lib/store/batch";

export default function DocumentInboxPage() {
  const items = useBatch((s) => s.items);
  const clear = useBatch((s) => s.clear);
  const add = useBatch((s) => s.add);
  const { activeCompany } = useAuth();
  const [mounted, setMounted] = useState(false);
  const [q, setQ] = useState("");

  function loadSample() {
    clear();
    add(SAMPLE_INVOICES);
    toast.success(`Loaded ${SAMPLE_INVOICES.length} sample documents`);
  }

  // avoid a hydration flash: the batch rehydrates from sessionStorage on mount
  useEffect(() => setMounted(true), []);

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

  return (
    <div className="space-y-7">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <p className="mb-1.5 font-mono text-[11px] font-medium uppercase tracking-[0.07em] text-brand">
            Workspace
          </p>
          <h1 className="flex items-center gap-2.5 font-display text-[25px] font-semibold leading-tight">
            Document inbox
            {mounted && items.length > 0 && (
              <span className="rounded-full bg-brand-subtle px-2.5 py-0.5 text-xs font-semibold text-brand-subtle-fg">
                {items.length} this session
              </span>
            )}
          </h1>
          <p className="mt-1 max-w-[74ch] text-[14px] text-muted">
            Invoices for <b className="text-fg">{activeCompany?.name ?? "this company"}</b>.
            The reader extracts each one; you review and export. Everything you
            save is scoped to the active company.
          </p>
        </div>
        <div className="flex items-center gap-2">
          {mounted && (
            <button
              onClick={loadSample}
              className={buttonClasses("outline")}
              title="Replace the session with offline demo data"
            >
              <Sparkles className="size-4" /> Load sample
            </button>
          )}
          {mounted && items.length > 0 && (
            <ExportMenu invoices={items.map((i) => i.invoice)} />
          )}
          <Link href="/invoices/new" className={buttonClasses("primary")}>
            <Plus className="size-4" /> New document
            <Kbd tone="onBrand">s</Kbd>
          </Link>
        </div>
      </div>

      {/* session working area */}
      <section className="space-y-2">
        <h2 className="text-[13px] font-semibold uppercase tracking-wide text-muted-2">
          This session
        </h2>
        <div className="overflow-hidden rounded-[var(--radius)] border border-border bg-surface shadow-[var(--shadow-card)]">
          <div className="flex items-center gap-3 border-b border-border p-4">
            <Input
              placeholder="Search by number or party"
              value={q}
              onChange={(e) => setQ(e.target.value)}
              disabled={!mounted || items.length === 0}
            />
            {mounted && items.length > 0 && (
              <button
                onClick={clear}
                className="shrink-0 text-sm text-muted hover:text-danger-fg"
              >
                Clear session
              </button>
            )}
          </div>

          {!mounted ? (
            <div className="space-y-2 p-4">
              {Array.from({ length: 4 }).map((_, i) => (
                <Skeleton key={i} className="h-12 w-full" />
              ))}
            </div>
          ) : items.length === 0 ? (
            <EmptyState onLoadSample={loadSample} />
          ) : filtered.length === 0 ? (
            <p className="px-6 py-16 text-center text-sm text-muted">
              No documents match “{q}”.
            </p>
          ) : (
            <InvoiceTable items={filtered} />
          )}
        </div>
      </section>

      {/* persisted, company-scoped history (F4.2) */}
      <SavedDocuments companyId={activeCompany?.id ?? null} />
    </div>
  );
}

function SavedDocuments({ companyId }: { companyId: string | null }) {
  // A disabled RQ v5 query is permanently `isPending`, so gate the skeleton on
  // `isLoading` (pending AND fetching) — never true while the query is disabled —
  // and handle the no-company case explicitly instead of a perpetual skeleton.
  const { data, isLoading, isError } = useQuery({
    queryKey: ["documents", companyId],
    queryFn: auth.listDocuments,
    enabled: !!companyId,
  });

  return (
    <section className="space-y-2">
      <h2 className="text-[13px] font-semibold uppercase tracking-wide text-muted-2">
        Saved documents
      </h2>
      <div className="overflow-x-auto rounded-[var(--radius)] border border-border bg-surface shadow-[var(--shadow-card)]">
        {!companyId ? (
          <div className="flex flex-col items-center gap-2 px-6 py-12 text-center">
            <span className="grid size-10 place-items-center rounded-full bg-brand-subtle text-brand">
              <Inbox className="size-5" />
            </span>
            <p className="text-sm font-medium text-fg">Select a company</p>
            <p className="max-w-sm text-[13px] text-muted">
              Choose an active company to see its saved documents.
            </p>
          </div>
        ) : isLoading ? (
          <div className="space-y-2 p-4">
            {Array.from({ length: 2 }).map((_, i) => (
              <Skeleton key={i} className="h-10 w-full" />
            ))}
          </div>
        ) : isError ? (
          <p className="px-6 py-10 text-center text-sm text-muted">
            Couldn&apos;t load saved documents.
          </p>
        ) : !data || data.length === 0 ? (
          <div className="flex flex-col items-center gap-2 px-6 py-12 text-center">
            <span className="grid size-10 place-items-center rounded-full bg-brand-subtle text-brand">
              <Inbox className="size-5" />
            </span>
            <p className="text-sm font-medium text-fg">Nothing saved yet</p>
            <p className="max-w-sm text-[13px] text-muted">
              Documents you process are stored against this company and appear
              here. Switching company shows that company&apos;s documents.
            </p>
          </div>
        ) : (
          <table className="w-full text-[13.5px]">
            <thead>
              <tr className="border-b border-border text-left text-[12px] uppercase tracking-wide text-muted-2">
                <th className="px-4 py-3 font-semibold">Document</th>
                <th className="px-4 py-3 font-semibold">Kind</th>
                <th className="px-4 py-3 font-semibold">Status</th>
                <th className="px-4 py-3 text-right font-semibold">Added</th>
                <th className="px-4 py-3 text-right font-semibold">Books</th>
              </tr>
            </thead>
            <tbody>
              {data.map((d) => (
                <SavedDocumentRow key={d.id} doc={d} />
              ))}
            </tbody>
          </table>
        )}
      </div>
    </section>
  );
}

function SavedDocumentRow({ doc: d }: { doc: DocumentRow }) {
  const state = useBridgeAction(d.id);
  // the engine never books these; say so rather than offer a button
  const unbookable =
    d.kind !== "invoice"
      ? "Reconciliation only"
      : d.status === "failed"
        ? "Can't book: reading failed"
        : null;
  const { bridge } = state;
  const showOutcome = !bridge.isIdle;

  return (
    <>
      <tr className="border-b border-line-soft last:border-0">
        <td className="px-4 py-3">
          <div className="font-medium text-fg">{d.filename}</div>
          {d.invoice_number && (
            <div className="font-mono text-[12px] text-muted">
              {d.invoice_number}
            </div>
          )}
        </td>
        <td className="px-4 py-3 capitalize text-muted">{d.kind}</td>
        <td className="px-4 py-3 capitalize text-muted">
          {d.status.replace(/_/g, " ")}
        </td>
        <td className="px-4 py-3 text-right tabular text-muted">
          {d.created_at
            ? new Date(d.created_at).toLocaleDateString("en-IN")
            : "—"}
        </td>
        <td className="whitespace-nowrap px-4 py-3 text-right">
          {unbookable ? (
            <span className="text-[12px] text-muted-2">{unbookable}</span>
          ) : (
            <BridgeButton state={state} variant="outline" />
          )}
        </td>
      </tr>
      {showOutcome && (
        <tr className="border-b border-line-soft bg-surface-muted last:border-0">
          <td colSpan={5} className="px-4 py-3">
            <BridgeOutcomePanel state={state} />
          </td>
        </tr>
      )}
    </>
  );
}

function EmptyState({ onLoadSample }: { onLoadSample: () => void }) {
  return (
    <div className="flex flex-col items-center justify-center gap-4 px-6 py-16 text-center">
      <span className="grid size-12 place-items-center rounded-full bg-brand-subtle text-brand">
        <FileText className="size-6" />
      </span>
      <div className="space-y-1">
        <p className="text-sm font-medium text-fg">No documents yet</p>
        <p className="max-w-sm text-sm text-muted">
          Upload a PDF to read it automatically, or enter one by hand. Session
          documents live here until you save or clear them.
        </p>
      </div>
      <div className="flex flex-wrap items-center justify-center gap-2">
        <Link href="/invoices/new" className={buttonClasses("primary")}>
          <Upload className="size-4" /> Upload or create a document
        </Link>
        <button onClick={onLoadSample} className={buttonClasses("outline")}>
          <Sparkles className="size-4" /> Load sample data
        </button>
      </div>
      <p className="text-xs text-muted-2">
        Sample data is offline demo content — no cloud or OCR needed.
      </p>
    </div>
  );
}
