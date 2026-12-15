"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";

import * as api from "@/lib/api";
import * as auth from "@/lib/api/auth";
import type { DocumentRow } from "@/lib/api/auth-types";
import { inboxPollInterval } from "@/lib/inbox";
import { getOriginalUrl } from "@/lib/api/retention";
import { documentVersion } from "@/lib/lifecycle";

export const inboxQueryOptions = (companyId: string | null) => ({
  queryKey: ["documents", companyId] as const,
  queryFn: auth.listDocuments,
  enabled: !!companyId,
  refetchInterval: (query: {
    state: { data: DocumentRow[] | undefined; status: string };
  }) => inboxPollInterval(query.state.data, query.state.status === "error"),
});

export const useInboxDocuments = (companyId: string | null) =>
  useQuery(inboxQueryOptions(companyId));

/**
 * The selected document's detail (rows never fetch it). Keyed under
 * ["documents"], so whatever invalidates the list refreshes it too. Polling
 * refetches only the list, so the row's version is part of the key: a polled
 * status, voucher or stale change fetches the detail again.
 */
export function useDocumentDetail(companyId: string | null, doc: DocumentRow) {
  return useQuery({
    queryKey: [
      "documents",
      companyId,
      "detail",
      doc.id,
      documentVersion(doc),
    ],
    queryFn: () => api.getDocument(doc.id),
    enabled: !!companyId,
    // keep the last view while a new version loads, but never another document's
    placeholderData: (previous) =>
      previous?.id === doc.id ? previous : undefined,
  });
}

/**
 * Soft-discard a document. The row leaves the cached list at once (so the
 * selection can't land back on it), then the list is fetched again — also
 * after a refusal, since the document may have changed under us.
 */
export function useDiscardDocument(companyId: string | null) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => api.discardDocument(id),
    onSuccess: (_, id) => {
      qc.setQueryData<DocumentRow[]>(["documents", companyId], (rows) =>
        rows?.filter((d) => d.id !== id)
      );
      toast.success("Document discarded");
    },
    onSettled: () => qc.invalidateQueries({ queryKey: ["documents"] }),
  });
}

/**
 * Queue a failed / rejected / stuck document to be read again; polling takes
 * over (the row shows Queued).
 */
export function useRequeueDocument() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => api.requeueDocument(id),
    onSuccess: () => toast.success("Queued to be read again"),
    onSettled: () => qc.invalidateQueries({ queryKey: ["documents"] }),
  });
}

/**
 * The original file's presigned URL (plan 0021 AC1). The URL expires in 5
 * minutes, so it is cached for 4 and re-fetched on demand when the file fails
 * to load. `enabled` gates it so a closed viewer never asks.
 */
export function useOriginalUrl(
  companyId: string | null,
  docId: string | null,
  enabled = true
) {
  return useQuery({
    queryKey: ["document-original", companyId, docId] as const,
    queryFn: () => getOriginalUrl(docId as string),
    enabled: enabled && !!companyId && !!docId,
    staleTime: 4 * 60 * 1000,
    retry: false,
  });
}
