"use client";

import { useState } from "react";

import type { EntryType, Ledger } from "@/lib/api/types";
import { ledgersForSlot, slotCreateKind, type EntrySlot } from "@/lib/entry";

import { Field, Select } from "./fields";
import { NewLedgerDialog } from "./new-ledger-dialog";

/**
 * A ledger select offering only the kinds its slot accepts (C1 `kind`), with
 * "＋ New" to create one of that kind (C3) and select it.
 */
export function LedgerPicker({
  label,
  slot,
  type,
  ledgers,
  value,
  onChange,
}: {
  label: string;
  slot: EntrySlot;
  type: EntryType;
  ledgers: Ledger[];
  value: string;
  onChange: (ledgerId: string) => void;
}) {
  const [creating, setCreating] = useState(false);
  const options = ledgersForSlot(ledgers, type, slot).map((l) => ({
    value: l.id,
    label: l.name,
  }));
  return (
    <div className="min-w-0">
      <Field label={label}>
        <Select
          name={slot}
          value={value}
          onChange={onChange}
          options={options}
          placeholder={options.length ? "Select…" : "— none yet —"}
        />
      </Field>
      <button
        type="button"
        data-new-ledger={slot}
        onClick={() => setCreating(true)}
        className="mt-1 text-[12px] font-medium text-brand hover:underline"
      >
        ＋ New ledger
      </button>
      {creating && (
        <NewLedgerDialog
          kind={slotCreateKind(type, slot)}
          onCreated={(ledger) => onChange(ledger.id)}
          onClose={() => setCreating(false)}
        />
      )}
    </div>
  );
}
