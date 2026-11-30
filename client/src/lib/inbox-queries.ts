"use client";

import { useQuery } from "@tanstack/react-query";

import * as api from "@/lib/api";
import * as auth from "@/lib/api/auth";
import type { DocumentRow } from "@/lib/api/auth-types";
import { inboxPollInterval } from "@/lib/inbox";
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
 * Keyed under ["documents"], so whatever invalidates the list refreshes it too.
 * Polling refetches only the list, so the row's version is part of the key: a
 * polled status or voucher change fetches the detail again.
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
