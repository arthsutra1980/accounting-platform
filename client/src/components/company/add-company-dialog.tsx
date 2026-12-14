"use client";

import { useRef, useState } from "react";

import type { CreateCompanyResult } from "@/lib/api/auth-types";

import { AddCompanyForm } from "./add-company-form";
import { BooksReady } from "./books-ready";

/**
 * The Add company modal. Its own backdrop rather than settings' `Dialog`, which
 * is itself a form (forms can't nest). It stays open while a create is running,
 * then shows what was set up.
 */
export function AddCompanyDialog({
  orgId,
  onClose,
  onCreated,
}: {
  orgId: string;
  onClose: () => void;
  onCreated: (result: CreateCompanyResult, name: string) => unknown;
}) {
  const busy = useRef(false);
  const [created, setCreated] = useState<CreateCompanyResult | null>(null);
  const close = () => {
    if (!busy.current) onClose();
  };

  return (
    <div
      className="fixed inset-0 z-[60] grid place-items-center bg-black/30 p-4"
      onMouseDown={close}
      onKeyDown={(e) => e.key === "Escape" && close()}
      role="dialog"
      aria-modal="true"
      aria-label="Add company"
    >
      <div
        onMouseDown={(e) => e.stopPropagation()}
        className="max-h-[90vh] w-full max-w-lg space-y-3 overflow-y-auto rounded-[16px] border border-border bg-surface p-5 shadow-2xl"
      >
        {created ? (
          <BooksReady
            year={created.financial_year}
            linkLabel="Set opening balances"
            continueLabel="Done"
            onLink={onClose}
            onContinue={onClose}
          />
        ) : (
          <>
            <h2 className="font-display text-[17px] font-semibold">
              Add company
            </h2>
            <AddCompanyForm
              orgId={orgId}
              submitLabel="Create company"
              onCancel={close}
              onBusyChange={(next) => (busy.current = next)}
              onCreated={async (result, name) => {
                await onCreated(result, name);
                setCreated(result);
              }}
            />
          </>
        )}
      </div>
    </div>
  );
}
