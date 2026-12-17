"use client";

/** Plan 0023 AC8: nothing is shown below the threshold or when unlimited. */
import { Notice } from "@/components/settings/parts";
import { formatBytes, limitReachedMessage } from "@/lib/storage";
import { useCompanyStorage } from "@/lib/storage-queries";

export function StorageBanner({ companyId }: { companyId: string | null }) {
  const { used, limit, warning, blocked } = useCompanyStorage(companyId);
  if (limit === null || (!warning && !blocked)) return null;
  if (blocked) return <Notice tone="bad">{limitReachedMessage(used, limit)}</Notice>;
  return (
    <div role="status">
      <Notice tone="warn">
        Storage: {formatBytes(used)} of {formatBytes(limit)} used.
      </Notice>
    </div>
  );
}
