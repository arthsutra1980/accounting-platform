"use client";

import Link from "next/link";
import { useEffect } from "react";
import { X, Zap } from "lucide-react";

import { useAuth } from "@/lib/auth/auth-context";
import { useCan } from "@/lib/auth/use-can";
import { useUI } from "@/lib/store/ui";

import { EntryBuilder } from "./entry-builder";

/** ⚡ Quick voucher: the New entry builder in a modal (`compact`). */
export function QuickVoucherModal() {
  const open = useUI((s) => s.quickVoucher);
  const close = useUI((s) => s.closeQuickVoucher);
  const { activeCompany } = useAuth();
  const canWrite = useCan("vouchers:write");
  const isOpen = !!open && canWrite;

  // Esc closes (a nested New ledger dialog stops the key first)
  useEffect(() => {
    if (!isOpen) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && close();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [isOpen, close]);

  if (!open || !isOpen) return null;

  return (
    <div
      className="fixed inset-0 z-50 grid place-items-center overflow-y-auto bg-black/30 p-4"
      onMouseDown={close}
      role="dialog"
      aria-modal="true"
      aria-label="Quick voucher"
    >
      <div
        className="w-full max-w-4xl rounded-[16px] border border-border bg-surface-muted p-5 shadow-2xl"
        onMouseDown={(e) => e.stopPropagation()}
      >
        <div className="mb-3 flex items-start justify-between gap-3">
          <div>
            <h2 className="flex items-center gap-2 font-display text-[18px] font-semibold">
              <Zap className="size-4 text-brand" /> Quick voucher
            </h2>
            <p className="mt-0.5 text-[12.5px] text-muted">
              Fast single-entry posting. For the full-page builder, open{" "}
              <Link
                href="/books/new-entry"
                onClick={close}
                className="font-medium text-brand"
              >
                New entry
              </Link>
              .
            </p>
          </div>
          <button
            type="button"
            onClick={close}
            aria-label="Close"
            className="rounded-md p-1.5 text-muted hover:bg-surface hover:text-fg"
          >
            <X className="size-4" />
          </button>
        </div>
        {activeCompany ? (
          <EntryBuilder
            key={open.nonce}
            compact
            initialType={open.type}
            onSaved={close}
          />
        ) : (
          <p className="text-[13px] text-muted">
            Select a company first to record an entry.
          </p>
        )}
      </div>
    </div>
  );
}
