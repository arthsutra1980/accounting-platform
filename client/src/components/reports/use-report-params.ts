"use client";

import { usePathname, useRouter, useSearchParams } from "next/navigation";

import { reportSearch } from "./params";

/**
 * A report's URL state. The calling route must sit inside <Suspense>
 * (`useSearchParams`).
 */
export function useReportParams<P extends object>(
  read: (query: { get(key: string): string | null }) => P
): [P, (next: P) => void] {
  const query = useSearchParams();
  const router = useRouter();
  const pathname = usePathname();
  return [
    read(query),
    (next: P) => {
      const qs = reportSearch(next);
      router.replace(qs ? `${pathname}?${qs}` : pathname, { scroll: false });
    },
  ];
}
