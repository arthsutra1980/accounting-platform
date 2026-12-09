"use client";

import { useState } from "react";

import { Field, FIELD, Select } from "@/components/entry/fields";
import { Dialog, Notice } from "@/components/settings/parts";
import { GST_RATES } from "@/lib/api/types";
import type { StockGroup } from "@/lib/api/types";
import {
  GROUP_NAME_MAX,
  parentChoices,
  stockGroupForm,
  stockGroupInput,
  stockGroupOptions,
  stockGroupPatch,
  stockGroupProblem,
  type StockGroupForm,
} from "@/lib/stock-groups";
import {
  useCreateStockGroup,
  useDeleteStockGroup,
  useUpdateStockGroup,
} from "@/lib/stock-queries";
import { cn } from "@/lib/utils";

const GST_OPTIONS = GST_RATES.map((r) => ({ value: r, label: `${r}%` }));

function GroupFields({
  form,
  set,
  groups,
  groupId,
}: {
  form: StockGroupForm;
  set: (patch: Partial<StockGroupForm>) => void;
  groups: StockGroup[];
  /** the group being edited (null on create) */
  groupId: string | null;
}) {
  return (
    <div className="grid gap-3 sm:grid-cols-2">
      <Field label="Group name" className="sm:col-span-2">
        <input
          name="name"
          autoFocus
          value={form.name}
          maxLength={GROUP_NAME_MAX}
          placeholder="e.g. Steel"
          onChange={(e) => set({ name: e.target.value })}
          className={FIELD}
        />
      </Field>
      <Field label="Under" className="sm:col-span-2">
        <Select
          name="parent_id"
          value={form.parent_id}
          onChange={(parent_id) => set({ parent_id })}
          placeholder="None (top level)"
          options={stockGroupOptions(parentChoices(groupId, groups))}
        />
      </Field>
      <Field label="HSN / SAC (optional)">
        <input
          name="hsn_sac"
          value={form.hsn_sac}
          inputMode="numeric"
          maxLength={8}
          placeholder="e.g. 7216"
          onChange={(e) => set({ hsn_sac: e.target.value.replace(/\D/g, "") })}
          className={cn(FIELD, "font-mono")}
        />
      </Field>
      <Field label="GST rate (optional)">
        <Select
          name="gst_rate"
          value={form.gst_rate}
          onChange={(gst_rate) => set({ gst_rate })}
          placeholder="Not set"
          options={GST_OPTIONS}
        />
      </Field>
      <Field label="Cess % (optional)">
        <input
          name="cess_rate"
          value={form.cess_rate}
          inputMode="decimal"
          maxLength={8}
          placeholder="No cess"
          onChange={(e) => set({ cess_rate: e.target.value })}
          className={cn(FIELD, "tabular")}
        />
      </Field>
    </div>
  );
}

function useForm(initial: StockGroupForm) {
  const [form, setForm] = useState(initial);
  const set = (patch: Partial<StockGroupForm>) =>
    setForm((f) => ({ ...f, ...patch }));
  return [form, set] as const;
}

/** SG2 */
export function NewStockGroupDialog({
  groups,
  onClose,
  onCreated,
}: {
  groups: StockGroup[];
  onClose: () => void;
  /** called with the created group just before the dialog closes */
  onCreated?: (group: StockGroup) => void;
}) {
  const create = useCreateStockGroup();
  const [form, set] = useForm(stockGroupForm());
  const [error, setError] = useState<string | null>(null);

  function confirm() {
    const problem = stockGroupProblem(form);
    if (problem) return setError(problem);
    setError(null);
    create.mutate(stockGroupInput(form), {
      onSuccess: (o) => {
        if (o.kind === "refused") return setError(o.message);
        onCreated?.(o.value);
        onClose();
      },
    });
  }

  return (
    <Dialog
      title="New stock group"
      confirmLabel="Create group"
      onConfirm={confirm}
      onClose={onClose}
      busy={create.isPending}
      error={error}
    >
      <GroupFields form={form} set={set} groups={groups} groupId={null} />
      <Notice>
        HSN/SAC and GST here are defaults: a new item in the group starts with
        them.
      </Notice>
    </Dialog>
  );
}

/** SG3: only changed keys are sent; no change → no call. */
export function EditStockGroupDialog({
  group,
  groups,
  onClose,
}: {
  group: StockGroup;
  groups: StockGroup[];
  onClose: () => void;
}) {
  const update = useUpdateStockGroup();
  const [form, set] = useForm(stockGroupForm(group));
  const [error, setError] = useState<string | null>(null);

  function confirm() {
    const problem = stockGroupProblem(form);
    if (problem) return setError(problem);
    const patch = stockGroupPatch(group, form);
    if (Object.keys(patch).length === 0) return onClose();
    setError(null);
    update.mutate(
      { id: group.id, patch },
      { onSuccess: (o) => (o.kind === "refused" ? setError(o.message) : onClose()) }
    );
  }

  return (
    <Dialog
      title={`Edit ${group.name}`}
      confirmLabel="Save"
      onConfirm={confirm}
      onClose={onClose}
      busy={update.isPending}
      error={error}
    >
      <GroupFields form={form} set={set} groups={groups} groupId={group.id} />
      <Notice>Changing these defaults affects new items only.</Notice>
    </Dialog>
  );
}

/** SG4: only while empty. */
export function DeleteStockGroupDialog({
  group,
  onClose,
}: {
  group: StockGroup;
  onClose: () => void;
}) {
  const del = useDeleteStockGroup();
  const [error, setError] = useState<string | null>(null);
  return (
    <Dialog
      title={`Delete ${group.name}?`}
      confirmLabel="Delete group"
      confirmTone="danger"
      onConfirm={() =>
        del.mutate(
          { id: group.id, name: group.name },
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
        It has no items or sub-groups. This can&apos;t be undone.
      </p>
    </Dialog>
  );
}
