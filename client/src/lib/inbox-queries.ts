"use client";

import { useQuery } from "@tanstack/react-query";

import * as api from "@/lib/api";
import * as auth from "@/lib/api/auth";
import type { DocumentRow } from "@/lib/api/auth-types";
import { inboxPollInterval } from "@/lib/inbox";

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

/** Keyed under ["documents"], so whatever refreshes the list refreshes it. */
export function useDocumentDetail(
  companyId: string | null,
  documentId: string,
  enabled: boolean
) {
  return useQuery({
    queryKey: ["documents", companyId, "detail", documentId],
    queryFn: () => api.getDocument(documentId),
    enabled: !!companyId && enabled,
  });
}
