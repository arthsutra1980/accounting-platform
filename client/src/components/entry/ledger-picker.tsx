"use client";

import type { EntryType, Ledger } from "@/lib/api/types";
import { ledgersForSlot, type EntrySlot } from "@/lib/entry";

import { Field, Select } from "./fields";

/** A ledger select offering only the kinds its slot accepts (C1 `kind`). */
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
  const options = ledgersForSlot(ledgers, type, slot).map((l) => ({
    value: l.id,
    label: l.name,
  }));
  return (
    <Field label={label}>
      <Select
        name={slot}
        value={value}
        onChange={onChange}
        options={options}
        placeholder={options.length ? "Select…" : "— none yet —"}
      />
    </Field>
  );
}
