"use client";

import { useState } from "react";

import { Field, FIELD, Select } from "@/components/entry/fields";
import { Dialog, Notice } from "@/components/settings/parts";
import type { PartyInput, PartyRow } from "@/lib/api/types";
import {
  emptyPartyForm,
  partyForm,
  partyInput,
  partyPatch,
  type PartyForm,
} from "@/lib/masters";
import {
  useCreateParty,
  useDeleteParty,
  useUpdateParty,
} from "@/lib/masters-queries";
import { REGISTRATION_TYPES } from "@/lib/settings";
import { STATE_SELECT_OPTIONS, stateFromGstin } from "@/lib/states";
import { cn } from "@/lib/utils";

type PartyType = PartyInput["party_type"];

/** The shared fields; a GSTIN naming a state fills and locks State (0010 FE3). */
function PartyFields({
  form,
  set,
  isNew,
  supplier,
}: {
  form: PartyForm;
  set: (patch: Partial<PartyForm>) => void;
  isNew: boolean;
  /** suppliers get the reverse-charge default (plan 0018 E-C4) */
  supplier: boolean;
}) {
  const gstinState = stateFromGstin(form.gstin);
  return (
    <div className="grid gap-3 sm:grid-cols-2">
      <Field label="Name" className="sm:col-span-2">
        <input
          name="name"
          autoFocus
          value={form.name}
          maxLength={120}
          onChange={(e) => set({ name: e.target.value })}
          className={FIELD}
        />
      </Field>
      <Field label="GSTIN (optional)">
        <input
          name="gstin"
          value={form.gstin}
          maxLength={20}
          placeholder="27AAAAA0000A1Z5"
          onChange={(e) => {
            const gstin = e.target.value.toUpperCase();
            const state = stateFromGstin(gstin);
            set(state ? { gstin, state_code: state } : { gstin });
          }}
          className={cn(FIELD, "font-mono uppercase")}
        />
      </Field>
      <Field label={gstinState ? "State (from the GSTIN)" : "State"}>
        <Select
          name="state_code"
          value={form.state_code}
          onChange={(state_code) => set({ state_code })}
          placeholder="Select…"
          options={STATE_SELECT_OPTIONS}
          disabled={!!gstinState}
        />
      </Field>
      <Field label="PAN (optional)">
        <input
          name="pan"
          value={form.pan}
          maxLength={10}
          onChange={(e) => set({ pan: e.target.value.toUpperCase() })}
          className={cn(FIELD, "font-mono uppercase")}
        />
      </Field>
      <Field label="Registration">
        <Select
          name="registration_type"
          value={form.registration_type}
          onChange={(v) =>
            set({ registration_type: v as PartyForm["registration_type"] })
          }
          placeholder={isNew ? "Automatic (from the GSTIN)" : "Select…"}
          options={REGISTRATION_TYPES.map((r) => ({ value: r, label: r }))}
        />
      </Field>
      <Field label="Address (optional)" className="sm:col-span-2">
        <input
          name="address"
          value={form.address}
          onChange={(e) => set({ address: e.target.value })}
          className={FIELD}
        />
      </Field>
      <Field label="PIN code (optional)">
        <input
          name="pincode"
          value={form.pincode}
          inputMode="numeric"
          maxLength={6}
          onChange={(e) => set({ pincode: e.target.value })}
          className={cn(FIELD, "tabular")}
        />
      </Field>
      {supplier && (
        <label className="inline-flex cursor-pointer items-start gap-2 text-[13px] text-fg sm:col-span-2">
          <input
            type="checkbox"
            name="reverse_charge_default"
            checked={form.reverse_charge_default}
            onChange={(e) => set({ reverse_charge_default: e.target.checked })}
            className="mt-0.5"
          />
          <span>
            Usually under reverse charge (e.g. GTA, legal services)
            <span className="block text-[12px] text-muted">
              New purchases from this supplier start with Reverse charge ticked.
            </span>
          </span>
        </label>
      )}
    </div>
  );
}

function useForm(initial: PartyForm) {
  const [form, setForm] = useState(initial);
  const set = (patch: Partial<PartyForm>) =>
    setForm((f) => ({ ...f, ...patch }));
  return [form, set] as const;
}

/** M5: a customer or supplier; the server places it and validates the rest. */
export function NewPartyDialog({
  initialType = "customer",
  onClose,
}: {
  initialType?: PartyType;
  onClose: () => void;
}) {
  const create = useCreateParty();
  const [type, setType] = useState<PartyType>(initialType);
  const [form, set] = useForm(emptyPartyForm());
  const [error, setError] = useState<string | null>(null);

  function confirm() {
    if (!form.name.trim()) return setError("Give the party a name.");
    setError(null);
    create.mutate(partyInput(type, form), {
      onSuccess: (o) => (o.kind === "refused" ? setError(o.message) : onClose()),
    });
  }

  return (
    <Dialog
      title="New party"
      confirmLabel="Add party"
      onConfirm={confirm}
      onClose={onClose}
      busy={create.isPending}
      error={error}
    >
      <Field label="Type">
        <Select
          name="party_type"
          value={type}
          onChange={(v) => setType(v as PartyType)}
          options={[
            { value: "customer", label: "Customer (Sundry Debtors)" },
            { value: "supplier", label: "Supplier (Sundry Creditors)" },
          ]}
        />
      </Field>
      <PartyFields form={form} set={set} isNew supplier={type === "supplier"} />
    </Dialog>
  );
}

/** M6: only changed keys are sent; a rename renames the party's ledger too. */
export function EditPartyDialog({
  party,
  supplier = false,
  onClose,
}: {
  party: PartyRow;
  /** listed under Suppliers */
  supplier?: boolean;
  onClose: () => void;
}) {
  const update = useUpdateParty();
  const [form, set] = useForm(partyForm(party));
  const [error, setError] = useState<string | null>(null);

  function confirm() {
    if (!form.name.trim()) return setError("Give the party a name.");
    const patch = partyPatch(party, form);
    if (Object.keys(patch).length === 0) return onClose();
    setError(null);
    update.mutate(
      { id: party.party_id, patch },
      { onSuccess: (o) => (o.kind === "refused" ? setError(o.message) : onClose()) }
    );
  }

  return (
    <Dialog
      title={`Edit ${party.name}`}
      confirmLabel="Save"
      onConfirm={confirm}
      onClose={onClose}
      busy={update.isPending}
      error={error}
    >
      <PartyFields form={form} set={set} isNew={false} supplier={supplier} />
      <Notice>
        Changes apply to new entries; posted vouchers keep their details.
      </Notice>
    </Dialog>
  );
}

/** M9: deletes the party and its ledger, only while unused. */
export function DeletePartyDialog({
  party,
  onClose,
}: {
  party: PartyRow;
  onClose: () => void;
}) {
  const del = useDeleteParty();
  const [error, setError] = useState<string | null>(null);
  return (
    <Dialog
      title={`Delete ${party.name}?`}
      confirmLabel="Delete party"
      confirmTone="danger"
      onConfirm={() =>
        del.mutate(
          { id: party.party_id, name: party.name },
          {
            onSuccess: (o) =>
              o.kind === "refused" ? setError(o.message) : onClose(),
          }
        )
      }
      onClose={onClose}
      busy={del.isPending}
      error={error}
    >
      <p className="text-[13px] text-muted">
        It has never been used, so the party and its ledger can be removed.
        This can&apos;t be undone.
      </p>
    </Dialog>
  );
}
