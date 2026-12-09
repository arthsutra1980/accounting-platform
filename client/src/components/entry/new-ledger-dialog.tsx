"use client";

import { useState } from "react";
import { Loader2, Plus } from "lucide-react";

import { Button } from "@/components/ui/button";
import type { AccountGroup, CreateLedgerInput, Ledger } from "@/lib/api/types";
import { useAccountGroups, useCreateLedger } from "@/lib/books-queries";
import { STATE_SELECT_OPTIONS } from "@/lib/states";

import { Field, FIELD, Select } from "./fields";

type Kind = CreateLedgerInput["kind"];

const TITLES: Record<Kind, string> = {
  customer: "New customer",
  supplier: "New supplier",
  bank: "New bank account",
  expense: "New expense ledger",
};

/**
 * Groups an expense ledger may go in: expense nature, but not Purchase
 * Accounts or anything under it (K11 — those are `purchase` ledgers).
 */
export function expenseLedgerGroups(groups: AccountGroup[]): AccountGroup[] {
  const byId = new Map(groups.map((g) => [g.id, g]));
  const underPurchase = (g: AccountGroup | undefined): boolean => {
    for (let at = g, hops = 0; at && hops < 20; hops++) {
      if (at.name === "Purchase Accounts") return true;
      at = at.parent_id ? byId.get(at.parent_id) : undefined;
    }
    return false;
  };
  return groups.filter((g) => g.nature === "expense" && !underPurchase(g));
}

/** The C3 body for what was typed — only the fields `kind` uses. */
export function toCreateLedgerInput(
  kind: Kind,
  values: {
    name: string;
    gstin: string;
    stateCode: string;
    groupId: string;
    /** supplier: usually under reverse charge (plan 0018 E-C4) */
    rcm?: boolean;
  }
): CreateLedgerInput {
  const input: CreateLedgerInput = { kind, name: values.name.trim() };
  if (kind === "customer" || kind === "supplier") {
    const gstin = values.gstin.trim().toUpperCase();
    if (gstin) input.gstin = gstin;
    if (values.stateCode) input.state_code = values.stateCode;
  }
  if (kind === "supplier" && values.rcm) input.reverse_charge_default = true;
  if (kind === "expense" && values.groupId)
    input.account_group_id = values.groupId;
  return input;
}

/**
 * "＋ New ledger" from an entry picker (C3). The server validates GSTIN, state
 * and duplicates; its 409/422 message is shown here and the dialog stays open.
 */
export function NewLedgerDialog({
  kind,
  onCreated,
  onClose,
}: {
  kind: Kind;
  onCreated: (ledger: Ledger) => void;
  onClose: () => void;
}) {
  const create = useCreateLedger();
  const groups = useAccountGroups();
  const [values, setValues] = useState({
    name: "",
    gstin: "",
    stateCode: "",
    groupId: "",
    rcm: false,
  });
  const [error, setError] = useState<string | null>(null);
  const isParty = kind === "customer" || kind === "supplier";
  const expenseGroups = expenseLedgerGroups(groups.data ?? []).map((g) => ({
    value: g.id,
    label: g.name,
  }));
  const set = (patch: Partial<typeof values>) =>
    setValues((v) => ({ ...v, ...patch }));

  function submit(e: React.FormEvent) {
    e.preventDefault();
    e.stopPropagation(); // never submit a form this dialog sits in
    if (!values.name.trim()) return setError("Give the ledger a name.");
    setError(null);
    create.mutate(toCreateLedgerInput(kind, values), {
      onSuccess: (outcome) => {
        if (outcome.kind === "refused") return setError(outcome.message);
        onCreated(outcome.ledger);
        onClose();
      },
    });
  }

  return (
    <div
      className="fixed inset-0 z-[60] grid place-items-center bg-black/30 p-4"
      onMouseDown={(e) => {
        e.stopPropagation(); // don't also close a Quick voucher modal behind
        onClose();
      }}
      onKeyDown={(e) => {
        if (e.key === "Escape") {
          e.stopPropagation();
          onClose();
        }
      }}
      role="dialog"
      aria-modal="true"
      aria-label={TITLES[kind]}
    >
      <form
        onSubmit={submit}
        onMouseDown={(e) => e.stopPropagation()}
        className="w-full max-w-sm space-y-3 rounded-[16px] border border-border bg-surface p-5 shadow-2xl"
      >
        <h2 className="flex items-center gap-2 font-display text-[17px] font-semibold">
          <Plus className="size-4 text-brand" /> {TITLES[kind]}
        </h2>
        <Field label="Name">
          <input
            name="ledgerName"
            autoFocus
            value={values.name}
            maxLength={120}
            onChange={(e) => set({ name: e.target.value })}
            className={FIELD}
          />
        </Field>
        {isParty && (
          <>
            <Field label="GSTIN (optional)">
              <input
                name="gstin"
                value={values.gstin}
                maxLength={15}
                placeholder="27AAAAA0000A1Z2"
                onChange={(e) => set({ gstin: e.target.value })}
                className={`${FIELD} font-mono uppercase`}
              />
            </Field>
            <Field label="State (needed without a GSTIN)">
              <Select
                name="stateCode"
                value={values.stateCode}
                onChange={(stateCode) => set({ stateCode })}
                placeholder={values.gstin.trim() ? "From the GSTIN" : "Select…"}
                options={STATE_SELECT_OPTIONS}
              />
            </Field>
            {kind === "supplier" && (
              <label className="flex cursor-pointer items-start gap-2 text-[13px] text-fg">
                <input
                  type="checkbox"
                  name="reverse_charge_default"
                  checked={values.rcm}
                  onChange={(e) => set({ rcm: e.target.checked })}
                  className="mt-0.5"
                />
                Usually under reverse charge (e.g. GTA, legal services)
              </label>
            )}
          </>
        )}
        {kind === "expense" && (
          <Field label="Group">
            <Select
              name="groupId"
              value={values.groupId}
              onChange={(groupId) => set({ groupId })}
              placeholder="Indirect Expenses (default)"
              options={expenseGroups}
            />
          </Field>
        )}
        {error && (
          <p role="alert" className="text-[13px] text-danger-fg">
            {error}
          </p>
        )}
        <div className="flex justify-end gap-2 pt-1">
          <Button type="button" variant="outline" size="sm" onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" size="sm" disabled={create.isPending}>
            {create.isPending && <Loader2 className="size-4 animate-spin" />}
            Create ledger
          </Button>
        </div>
      </form>
    </div>
  );
}
