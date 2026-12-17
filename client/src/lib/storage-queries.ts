"use client";

import { useQuery } from "@tanstack/react-query";

import { getCompanyStorage, STORAGE_QUIET } from "@/lib/api/company-storage";

/**
 * The warning (at the admin's threshold) and blocked (at 100 %) states for the
 * upload area. Both are false while unknown: the server's 409 is the real guard.
 */
export function useCompanyStorage(companyId: string | null) {
  const { data } = useQuery({
    queryKey: ["company-storage", companyId],
    queryFn: getCompanyStorage,
    enabled: !!companyId,
    retry: false,
    meta: { quietStatuses: STORAGE_QUIET },
  });
  const limit = data?.limit_bytes ?? null;
  const used = data?.used_bytes ?? 0;
  const blocked = limit !== null && used >= limit;
  const warning =
    !blocked && limit !== null && used * 100 >= (data?.warn_percent ?? 100) * limit;
  return { used, limit, warning, blocked };
}
