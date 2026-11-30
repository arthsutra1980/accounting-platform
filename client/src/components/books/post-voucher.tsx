"use client";

import { useState } from "react";
import { BookCheck, Loader2 } from "lucide-react";

import { Button } from "@/components/ui/button";
import type { Voucher } from "@/lib/api/types";
import { can } from "@/lib/auth/permissions";
import { useAuth } from "@/lib/auth/auth-context";
import { usePostVoucher } from "@/lib/books-queries";

/** Post a draft, behind an inline confirmation (posting can't be edited away). */
export function PostVoucher({
  voucher,
}: {
  voucher: Pick<Voucher, "id" | "status">;
}) {
  const { activeCompany, activeOrg } = useAuth();
  const post = usePostVoucher();
  const [confirming, setConfirming] = useState(false);

  if (voucher.status !== "draft") return null;

  if (!can(activeCompany?.role ?? activeOrg?.role, "vouchers:post"))
    return (
      <p className="rounded-lg bg-surface-muted px-4 py-3 text-[13px] text-muted">
        This draft is waiting for someone with posting rights to approve it.
      </p>
    );

  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-[var(--radius)] border border-border bg-brand-tint px-4 py-3">
        <p className="max-w-[60ch] text-[13px] text-fg">
          {confirming
            ? "Post this voucher to the ledger? It gets a number and can then only be cancelled or reversed, not edited."
            : "This is a draft. It has no effect on the books until it is posted."}
        </p>
        <div className="flex items-center gap-2">
          {confirming ? (
            <>
              <Button
                variant="outline"
                size="sm"
                disabled={post.isPending}
                onClick={() => setConfirming(false)}
              >
                Keep as draft
              </Button>
              <Button
                size="sm"
                disabled={post.isPending}
                onClick={() =>
                  post.mutate(voucher.id, {
                    onSettled: () => setConfirming(false),
                  })
                }
              >
                {post.isPending && <Loader2 className="size-4 animate-spin" />}
                Confirm post
              </Button>
            </>
          ) : (
            <Button size="sm" onClick={() => setConfirming(true)}>
              <BookCheck className="size-4" /> Post voucher
            </Button>
          )}
        </div>
      </div>
      {post.error && (
        <p role="alert" className="text-[13px] text-danger-fg">
          {post.error.message}
        </p>
      )}
    </div>
  );
}
