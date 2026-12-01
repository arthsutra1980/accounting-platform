"use client";

import Link from "next/link";
import { BookPlus, Loader2 } from "lucide-react";

import { BridgeResults } from "@/components/books/bridge-results";
import { SET_UP_BOOKS_HREF } from "@/components/settings/books-hints";
import { Button } from "@/components/ui/button";
import type { BridgeItem } from "@/lib/api/types";
import { useAuth } from "@/lib/auth/auth-context";
import { can } from "@/lib/auth/permissions";
import { indianFinancialYear } from "@/lib/books";
import { useBridgeDocument, useCreateFinancialYear } from "@/lib/books-queries";

/**
 * "Post to books": bridge a stored document into DRAFT vouchers (nothing is
 * posted here), then show what happened to each invoice in it.
 */
export function useBridgeAction(documentId: string) {
  const { activeCompany, activeOrg } = useAuth();
  const role = activeCompany?.role ?? activeOrg?.role;
  return {
    bridge: useBridgeDocument(),
    documentId,
    canBridge: can(role, "vouchers:write"),
    canManagePeriods: can(role, "periods:manage"),
  };
}

type BridgeState = ReturnType<typeof useBridgeAction>;

export function BridgeButton({
  state,
  variant = "primary",
}: {
  state: BridgeState;
  variant?: "primary" | "outline";
}) {
  const { bridge, documentId, canBridge } = state;
  if (!canBridge) return null;
  return (
    <Button
      size="sm"
      variant={variant}
      disabled={bridge.isPending}
      onClick={() => bridge.mutate(documentId)}
    >
      {bridge.isPending ? (
        <Loader2 className="size-4 animate-spin" />
      ) : (
        <BookPlus className="size-4" />
      )}
      Post to books
    </Button>
  );
}

/** NO_FY messages name the uncovered date; offer to create the year for it. */
export function CreateYear({
  item,
  onCreated,
}: {
  item: BridgeItem;
  onCreated: () => void;
}) {
  const create = useCreateFinancialYear();
  const date = /\d{4}-\d{2}-\d{2}/.exec(item.message ?? "")?.[0];
  const year = date ? indianFinancialYear(date) : null;
  if (!year) return null;
  return (
    <Button
      size="sm"
      variant="outline"
      disabled={create.isPending}
      onClick={() => create.mutate(year, { onSuccess: onCreated })}
    >
      {create.isPending && <Loader2 className="size-4 animate-spin" />}
      Create {year.label} (Apr–Mar) and retry
    </Button>
  );
}

export function BridgeOutcomePanel({ state }: { state: BridgeState }) {
  const { bridge, documentId, canManagePeriods } = state;
  const outcome = bridge.data;
  if (bridge.isPending)
    return <p className="text-[13px] text-muted">Creating draft vouchers…</p>;
  if (bridge.error)
    return (
      <p role="alert" className="text-[13px] text-danger-fg">
        {bridge.error.message}
      </p>
    );
  if (!outcome) return null;
  return (
    <div className="space-y-2" aria-live="polite">
      {outcome.kind === "refused" && (
        <p role="alert" className="text-[13px] font-medium text-danger-fg">
          Not booked: {outcome.message}
        </p>
      )}
      <BridgeResults
        items={outcome.items}
        errorAction={(item) =>
          item.error_code !== "NO_FY" ? null : canManagePeriods ? (
            <span className="flex flex-wrap items-center gap-2">
              <CreateYear
                item={item}
                onCreated={() => bridge.mutate(documentId)}
              />
              <Link
                href={SET_UP_BOOKS_HREF}
                className="text-[12.5px] font-medium text-brand hover:underline"
              >
                Set up books
              </Link>
            </span>
          ) : (
            <span className="text-[12.5px] text-muted">
              Ask your admin to set up the books.
            </span>
          )
        }
      />
    </div>
  );
}
