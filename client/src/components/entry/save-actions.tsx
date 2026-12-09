"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import { BookCheck, Loader2, Save } from "lucide-react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import type { EntryIntent } from "@/lib/api/types";
import { useAuth } from "@/lib/auth/auth-context";
import { can } from "@/lib/auth/permissions";
import { useSaveEntry } from "@/lib/books-queries";
import type { SaveMode } from "@/lib/entry";

/**
 * Save draft (always) and Save & post (only for `vouchers:post` holders —
 * maker-checker). Both wait for a balanced preview of the current intent; the
 * server recomputes the lines on save anyway (C5).
 */
export function SaveActions({
  intent,
  ready,
  postBlocked = false,
  postNeeds = null,
  onSaved,
}: {
  intent: EntryIntent | null;
  /** the on-screen preview is for this intent and balanced */
  ready: boolean;
  /** K9 `block`: cash would go below zero — Save draft stays available */
  postBlocked?: boolean;
  /** plan 0018 A6: why Save & post must wait (Regular supplier, no invoice no./date) */
  postNeeds?: string | null;
  onSaved?: () => void;
}) {
  const router = useRouter();
  const { activeCompany, activeOrg } = useAuth();
  const canPost = can(activeCompany?.role ?? activeOrg?.role, "vouchers:post");
  const save = useSaveEntry();
  const [mode, setMode] = useState<SaveMode | null>(null);
  const [refusal, setRefusal] = useState<string | null>(null);

  function run(chosen: SaveMode) {
    if (!intent) return;
    setMode(chosen);
    setRefusal(null);
    save.mutate(
      { intent, mode: chosen },
      {
        onSuccess: (outcome) => {
          if (outcome.kind === "refused") return setRefusal(outcome.message);
          // posting refused: the draft is saved — land on it and say why
          if (outcome.postError) toast.error(outcome.postError);
          onSaved?.();
          router.push(`/books/vouchers/${outcome.voucher.id}`);
        },
      }
    );
  }

  const disabled = !intent || !ready || save.isPending;
  return (
    <div className="space-y-2">
      <div className="flex flex-wrap justify-end gap-2">
        <Button
          variant={canPost ? "outline" : "primary"}
          disabled={disabled}
          onClick={() => run("draft")}
        >
          {save.isPending && mode === "draft" ? (
            <Loader2 className="size-4 animate-spin" />
          ) : (
            <Save className="size-4" />
          )}
          Save draft
        </Button>
        {canPost && (
          <Button
            disabled={disabled || postBlocked || !!postNeeds}
            title={
              postNeeds
                ? postNeeds
                : postBlocked
                  ? "Cash would go below zero — record the cash coming in first"
                  : undefined
            }
            onClick={() => run("post")}
          >
            {save.isPending && mode === "post" ? (
              <Loader2 className="size-4 animate-spin" />
            ) : (
              <BookCheck className="size-4" />
            )}
            Save &amp; post
          </Button>
        )}
      </div>
      {!canPost && (
        <p className="text-right text-[12px] text-muted">
          Drafts are posted by someone with posting rights.
        </p>
      )}
      {refusal && (
        <p role="alert" className="text-[13px] text-danger-fg">
          {refusal}
        </p>
      )}
    </div>
  );
}
