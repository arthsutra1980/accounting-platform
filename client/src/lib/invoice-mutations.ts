"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";

import * as api from "@/lib/api";
import type { ExportKind, Invoice, ReconSummary } from "@/lib/api";
import { useBatch } from "@/lib/store/batch";

/**
 * Upload files. /extract only queues them (202); the inbox polls until each is
 * read, so nothing is added to the session batch here.
 */
export function useExtract() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (files: File[]) => api.extract(files),
    onSuccess: ({ documents }) => {
      const repeats = documents.filter((d) => d.duplicate).length;
      const queued = documents.length - repeats;
      if (repeats)
        toast.info(
          `${repeats} file${repeats === 1 ? " was" : "s were"} already uploaded`
        );
      if (queued)
        toast.success(
          `${queued} file${queued === 1 ? "" : "s"} uploaded — reading now`
        );
      // not returned: the mutation shouldn't stay pending for the refetch
      void qc.invalidateQueries({ queryKey: ["documents"] });
    },
  });
}

/** Import GSTR-2A workbook rows as purchase vouchers into the session batch. */
export function useImportGstr2a() {
  const addDocuments = useBatch((s) => s.addDocuments);
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (files: File[]) => api.importGstr2a(files),
    onSuccess: ({ documents }, files) => {
      addDocuments(documents, files);
      qc.invalidateQueries({ queryKey: ["documents"] });
      const invoices = documents.flatMap((d) => d.invoices);
      toast.success(
        `${invoices.length} GSTR-2A row${invoices.length === 1 ? "" : "s"} imported`
      );
    },
  });
}

/** Reconcile the session's books invoices against imported GSTR-2A rows. */
export function useReconcile() {
  return useMutation({
    mutationFn: (invoices: Invoice[]) =>
      api.reconcile(invoices) as Promise<ReconSummary>,
  });
}

/** Download a Tally export for the current batch. */
export function useExport() {
  return useMutation({
    mutationFn: ({
      kind,
      invoices,
    }: {
      kind: ExportKind;
      invoices: Invoice[];
    }) => api.downloadExport(kind, invoices),
    onSuccess: () => toast.success("Download started"),
  });
}

/** Re-derive tax, journal, classification and exceptions after an edit. */
export function useRecompute(id: string) {
  const updateInvoice = useBatch((s) => s.updateInvoice);
  return useMutation({
    mutationFn: (invoice: Invoice) => api.recompute([invoice]),
    onSuccess: (result) => {
      const recomputed = result[0];
      if (recomputed) {
        updateInvoice(id, recomputed, false);
        toast.success("Recomputed");
      }
    },
  });
}
