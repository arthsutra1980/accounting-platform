"use client";

/**
 * Plan 0023 AC7: why a suspended person can't sign in. The URL carries only an
 * opaque notice token; the reason is fetched here and rendered as plain text.
 */
import { useQuery } from "@tanstack/react-query";

import { getSuspensionNotice } from "@/lib/api/auth";

export type BlockedCode = "suspended" | "org_suspended";

/** The AC2 message, for when there is no readable notice. */
const FALLBACK: Record<BlockedCode, string> = {
  suspended: "Your access has been suspended. Contact support.",
  org_suspended:
    "Access to your organization has been suspended. Contact support.",
};

export const isBlockedCode = (code: string | null): code is BlockedCode =>
  code === "suspended" || code === "org_suspended";

const longDate = (iso: string) =>
  new Date(iso).toLocaleDateString("en-GB", {
    day: "numeric",
    month: "short",
    year: "numeric",
  });

export function BlockedNotice({
  code,
  token,
}: {
  code: BlockedCode;
  token: string | null;
}) {
  const { data: notice, isLoading } = useQuery({
    queryKey: ["suspension-notice", token],
    queryFn: () => getSuspensionNotice(token!),
    enabled: !!token,
    retry: false,
    staleTime: 0,
  });

  if (isLoading) return <p className="mb-4 text-[13px] text-muted">Checking…</p>;

  if (notice?.active)
    return (
      <p
        role="status"
        className="mb-4 rounded-[10px] bg-success-bg px-3 py-2 text-[13px] text-success-fg"
      >
        Your access is back — sign in again
      </p>
    );

  return (
    <div
      role="alert"
      className="mb-4 space-y-1.5 rounded-[10px] bg-danger-bg px-3 py-2.5 text-[13px] text-danger-fg"
    >
      <p className="font-semibold">{notice ? notice.message : FALLBACK[code]}</p>
      {notice && (
        <>
          {notice.reason && (
            <p className="whitespace-pre-wrap break-words">
              Reason: {notice.reason}
            </p>
          )}
          {notice.suspended_at && <p>Suspended on {longDate(notice.suspended_at)}</p>}
          <p>Contact support</p>
        </>
      )}
    </div>
  );
}
