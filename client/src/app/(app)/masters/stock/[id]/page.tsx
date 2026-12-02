"use client";

import { useParams, usePathname, useRouter, useSearchParams } from "next/navigation";
import { Suspense } from "react";

import {
  readMovementParams,
  StockMovementsView,
  type MovementParams,
} from "@/components/masters/stock-movements";

function MovementsRoute() {
  const { id } = useParams<{ id: string }>();
  const params = useSearchParams();
  const router = useRouter();
  const pathname = usePathname();
  return (
    <StockMovementsView
      itemId={id}
      params={readMovementParams(params)}
      onChange={(next: MovementParams) => {
        const q = new URLSearchParams();
        for (const [k, v] of Object.entries(next)) if (v) q.set(k, v);
        const qs = q.toString();
        router.replace(qs ? `${pathname}?${qs}` : pathname, { scroll: false });
      }}
    />
  );
}

export default function StockMovementsPage() {
  return (
    <Suspense>
      <MovementsRoute />
    </Suspense>
  );
}
