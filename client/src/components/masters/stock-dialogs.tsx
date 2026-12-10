"use client";

import { useState } from "react";
import { Plus, X } from "lucide-react";

import { Field, FIELD, Select } from "@/components/entry/fields";
import { Dialog, Notice } from "@/components/settings/parts";
import { GST_RATES } from "@/lib/api/types";
import type { OpeningStock, StockGroup, StockItemRow } from "@/lib/api/types";
import { isNoYear } from "@/lib/masters";
import {
  derivedRate,
  emptyStockItemForm,
  formatRate,
  formatValue,
  NAME_MAX,
  newOpeningRow,
  openingProblem,
  openingRows,
  openingStockInput,
  openingUnchanged,
  stockItemForm,
  stockItemInput,
  stockItemPatch,
  stockItemProblem,
  UQC_UNITS,
  type OpeningRow,
  type StockItemForm,
} from "@/lib/stock";
import {
  useCreateStockItem,
  useDeleteStockItem,
  useOpeningStock,
  useSetOpeningStock,
  useStockAccess,
  useStockGroups,
  useStockItems,
  useUpdateStockItem,
} from "@/lib/stock-queries";
import {
  groupDefaults,
  stockGroupOptions,
  stockGroupTree,
} from "@/lib/stock-groups";
import { cn } from "@/lib/utils";

import { NewStockGroupDialog } from "./stock-group-dialogs";

const GST_OPTIONS = GST_RATES.map((r) => ({ value: r, label: `${r}%` }));

function unitOptions(current: string) {
  const units: string[] = [...UQC_UNITS];
  if (current && !units.includes(current)) units.push(current);
  return units.map((u) => ({ value: u, label: u }));
}

/** The shared item fields. */
function ItemFields({
  form,
  set,
  unitLockedReason,
  groups,
  onGroup,
  onNewGroup,
  currentGroup,
}: {
  form: StockItemForm;
  set: (patch: Partial<StockItemForm>) => void;
  unitLockedReason?: string | null;
  groups: StockGroup[];
  onGroup: (groupId: string) => void;
  /** when given, a "+ New group" link opens the create-group dialog */
  onNewGroup?: () => void;
  /** the item's saved group, offered while the list is still loading */
  currentGroup?: { value: string; label: string } | null;
}) {
  const groupChoices = stockGroupOptions(stockGroupTree(groups));
  if (currentGroup && !groups.some((g) => g.id === currentGroup.value))
    groupChoices.push(currentGroup);
  return (
    <div className="grid gap-3 sm:grid-cols-2">
      <Field label="Item name" className="sm:col-span-2">
        <input
          name="name"
          autoFocus
          value={form.name}
          maxLength={NAME_MAX}
          placeholder="e.g. USB-C Charger 65W"
          onChange={(e) => set({ name: e.target.value })}
          className={FIELD}
        />
      </Field>
      <Field label="Group (optional)" className="sm:col-span-2">
        <Select
          name="group_id"
          value={form.group_id}
          onChange={onGroup}
          placeholder="No group"
          options={groupChoices}
        />
        {onNewGroup && (
          <button
            type="button"
            onClick={onNewGroup}
            className="mt-1 text-[12px] font-medium text-brand hover:underline"
          >
            ＋ New group
          </button>
        )}
      </Field>
      <Field label="Unit">
        <Select
          name="unit"
          value={form.unit}
          onChange={(unit) => set({ unit })}
          options={unitOptions(form.unit)}
          disabled={!!unitLockedReason}
        />
        {unitLockedReason && (
          <span className="mt-1 block text-[11.5px] text-muted">
            {unitLockedReason}
          </span>
        )}
      </Field>
      <Field label="GST rate">
        <Select
          name="gst_rate"
          value={form.gst_rate}
          onChange={(gst_rate) => set({ gst_rate })}
          placeholder="Select…"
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
      <Field label="HSN / SAC (optional)">
        <input
          name="hsn_sac"
          value={form.hsn_sac}
          inputMode="numeric"
          maxLength={8}
          placeholder="e.g. 8504"
          onChange={(e) => set({ hsn_sac: e.target.value.replace(/\D/g, "") })}
          className={cn(FIELD, "font-mono")}
        />
      </Field>
      <Field label="Reorder level (optional)">
        <input
          name="reorder_level"
          value={form.reorder_level}
          inputMode="decimal"
          onChange={(e) => set({ reorder_level: e.target.value })}
          className={cn(FIELD, "tabular")}
        />
      </Field>
    </div>
  );
}

/** `groups` plus `extra`, unless it is already listed. */
function withGroup(groups: StockGroup[], extra: StockGroup | null) {
  return extra && !groups.some((g) => g.id === extra.id)
    ? [...groups, extra]
    : groups;
}

function useForm(initial: StockItemForm) {
  const [form, setForm] = useState(initial);
  const set = (patch: Partial<StockItemForm>) =>
    setForm((f) => ({ ...f, ...patch }));
  return [form, set] as const;
}

/** S2. `onCreated` lets New entry select the new item at once. */
export function NewStockItemDialog({
  onClose,
  onCreated,
  initialName = "",
}: {
  onClose: () => void;
  onCreated?: (item: StockItemRow) => void;
  initialName?: string;
}) {
  const create = useCreateStockItem();
  const [form, set] = useForm({ ...emptyStockItemForm(), name: initialName });
  const [error, setError] = useState<string | null>(null);
  const listed = useStockGroups().data;
  const [creatingGroup, setCreatingGroup] = useState(false);
  // the group just created: the cached list is stale until it refetches
  const [extraGroup, setExtraGroup] = useState<StockGroup | null>(null);
  const groups = withGroup(listed ?? [], extraGroup);
  // which of HSN / GST currently hold a value a group put there
  const [filled, setFilled] = useState({
    hsn_sac: false,
    gst_rate: false,
    cess_rate: false,
  });

  function edit(patch: Partial<StockItemForm>) {
    setFilled((f) => ({
      hsn_sac: f.hsn_sac && patch.hsn_sac === undefined,
      gst_rate: f.gst_rate && patch.gst_rate === undefined,
      cess_rate: f.cess_rate && patch.cess_rate === undefined,
    }));
    set(patch);
  }

  /**
   * Create only (D-B1): the group's HSN / GST fill the form and stay
   * editable. A value an earlier group filled in doesn't outlive it.
   */
  function chooseGroup(group_id: string, list: StockGroup[] = groups) {
    const from = groupDefaults(group_id, list);
    const patch: Partial<StockItemForm> = { group_id };
    for (const key of ["hsn_sac", "gst_rate", "cess_rate"] as const) {
      if (from[key]) patch[key] = from[key];
      else if (filled[key]) patch[key] = emptyStockItemForm()[key];
    }
    setFilled({
      hsn_sac: !!from.hsn_sac,
      gst_rate: !!from.gst_rate,
      cess_rate: !!from.cess_rate,
    });
    set(patch);
  }

  function confirm() {
    const problem = stockItemProblem(form);
    if (problem) return setError(problem);
    setError(null);
    create.mutate(stockItemInput(form), {
      onSuccess: (o) => {
        if (o.kind === "refused") return setError(o.message);
        onCreated?.(o.value);
        onClose();
      },
    });
  }

  return (
    <>
      <Dialog
        title="Add stock item"
        confirmLabel="Add item"
        onConfirm={confirm}
        onClose={onClose}
        busy={create.isPending}
        error={error}
      >
        <ItemFields
          form={form}
          set={edit}
          groups={groups}
          onGroup={chooseGroup}
          onNewGroup={() => setCreatingGroup(true)}
        />
        <Notice>
          Quantities move only through posted entries: opening stock, purchases
          and sales with items. Set opening quantities from Opening stock.
        </Notice>
      </Dialog>
      {/* a sibling, not a child: no nested forms, Escape closes only this one */}
      {creatingGroup && (
        <NewStockGroupDialog
          groups={groups}
          onCreated={(g) => {
            setExtraGroup(g);
            chooseGroup(g.id, withGroup(groups, g));
          }}
          onClose={() => setCreatingGroup(false)}
        />
      )}
    </>
  );
}

/** S3: only changed keys are sent; no change → no call. */
export function EditStockItemDialog({
  item,
  onClose,
}: {
  item: StockItemRow;
  onClose: () => void;
}) {
  const update = useUpdateStockItem();
  const [form, set] = useForm(stockItemForm(item));
  const [error, setError] = useState<string | null>(null);
  const [creatingGroup, setCreatingGroup] = useState(false);
  const [extraGroup, setExtraGroup] = useState<StockGroup | null>(null);
  const groups = withGroup(useStockGroups().data ?? [], extraGroup);

  function confirm() {
    const problem = stockItemProblem(form);
    if (problem) return setError(problem);
    const patch = stockItemPatch(item, form);
    if (Object.keys(patch).length === 0) return onClose();
    setError(null);
    update.mutate(
      { id: item.id, patch },
      { onSuccess: (o) => (o.kind === "refused" ? setError(o.message) : onClose()) }
    );
  }

  return (
    <>
      <Dialog
        title={`Edit ${item.name}`}
        confirmLabel="Save"
        onConfirm={confirm}
        onClose={onClose}
        busy={update.isPending}
        error={error}
      >
        <ItemFields
          form={form}
          set={set}
          groups={groups}
          onGroup={(group_id) => set({ group_id })}
          onNewGroup={() => setCreatingGroup(true)}
          currentGroup={
            item.group_id
              ? { value: item.group_id, label: item.group_name ?? "Current group" }
              : null
          }
          unitLockedReason={
            item.can_edit_unit ? null : "The unit can't change after the item is used."
          }
        />
        <Notice>
          Changes apply to new entries; posted vouchers keep their details.
        </Notice>
      </Dialog>
      {creatingGroup && (
        <NewStockGroupDialog
          groups={groups}
          onCreated={(g) => {
            setExtraGroup(g);
            set({ group_id: g.id });
          }}
          onClose={() => setCreatingGroup(false)}
        />
      )}
    </>
  );
}

/** S4: only while unused. */
export function DeleteStockItemDialog({
  item,
  onClose,
}: {
  item: StockItemRow;
  onClose: () => void;
}) {
  const del = useDeleteStockItem();
  const [error, setError] = useState<string | null>(null);
  return (
    <Dialog
      title={`Delete ${item.name}?`}
      confirmLabel="Delete item"
      confirmTone="danger"
      onConfirm={() =>
        del.mutate(
          { id: item.id, name: item.name },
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
        It has never been used, so it can be removed. This can&apos;t be undone.
      </p>
    </Dialog>
  );
}

// ——— S6 opening stock ——————————————————————————————————————————————

/** The editor, mounted once S6 has loaded (rows start from the server's). */
function OpeningEditor({
  opening,
  items,
  onClose,
}: {
  opening: OpeningStock;
  items: StockItemRow[];
  onClose: () => void;
}) {
  const access = useStockAccess();
  const save = useSetOpeningStock();
  const [rows, setRows] = useState<OpeningRow[]>(() =>
    opening.lines.length ? openingRows(opening) : [newOpeningRow()]
  );
  const [error, setError] = useState<string | null>(null);
  const readOnly = !opening.editable || !access.setOpening;

  const setRow = (key: string, patch: Partial<OpeningRow>) =>
    setRows((rs) => rs.map((r) => (r.key === key ? { ...r, ...patch } : r)));

  // the server's lines name items the S1 list may not (e.g. another FY view)
  const options = [
    ...items.map((i) => ({ value: i.id, label: `${i.name} (${i.unit})` })),
    ...opening.lines
      .filter((l) => !items.some((i) => i.id === l.stock_item_id))
      .map((l) => ({ value: l.stock_item_id, label: `${l.name} (${l.unit})` })),
  ];

  function confirm() {
    const problem = openingProblem(rows);
    if (problem) return setError(problem);
    if (openingUnchanged(opening, rows)) return onClose();
    setError(null);
    save.mutate(openingStockInput(rows), {
      onSuccess: (o) => (o.kind === "refused" ? setError(o.message) : onClose()),
    });
  }

  return (
    <Dialog
      title={`Opening stock · ${opening.fy_label}`}
      confirmLabel="Save opening stock"
      onConfirm={confirm}
      onClose={onClose}
      busy={save.isPending}
      disabled={readOnly}
      error={error}
      wide
    >
      {!opening.editable && opening.reason_not_editable && (
        <Notice tone="warn">{opening.reason_not_editable}</Notice>
      )}
      {opening.editable && !access.setOpening && (
        <Notice>
          Your role can view opening stock but not change it. Ask an admin or
          finance manager.
        </Notice>
      )}
      <div className="overflow-x-auto">
        <table className="w-full text-[13px]" aria-label="Opening stock">
          <thead>
            <tr className="text-left text-[11.5px] uppercase tracking-wide text-muted-2">
              <th className="py-1.5 pr-2 font-semibold">Item</th>
              <th className="w-24 py-1.5 pr-2 text-right font-semibold">Qty</th>
              <th className="w-32 py-1.5 pr-2 text-right font-semibold">Value (₹)</th>
              <th className="w-28 py-1.5 pr-2 text-right font-semibold">Rate</th>
              <th className="w-8" />
            </tr>
          </thead>
          <tbody>
            {rows.map((r, i) => {
              const rate = derivedRate(r.qty, r.value);
              return (
                <tr key={r.key} data-row={i}>
                  <td className="py-1 pr-2">
                    <Select
                      name={`item-${i}`}
                      value={r.stock_item_id}
                      onChange={(v) => setRow(r.key, { stock_item_id: v })}
                      placeholder="Choose an item…"
                      options={options}
                      disabled={readOnly}
                    />
                  </td>
                  <td className="py-1 pr-2">
                    <input
                      name={`qty-${i}`}
                      aria-label="Quantity"
                      inputMode="decimal"
                      value={r.qty}
                      disabled={readOnly}
                      onChange={(e) => setRow(r.key, { qty: e.target.value })}
                      className={cn(FIELD, "text-right tabular")}
                    />
                  </td>
                  <td className="py-1 pr-2">
                    <input
                      name={`value-${i}`}
                      aria-label="Value"
                      inputMode="decimal"
                      value={r.value}
                      disabled={readOnly}
                      onChange={(e) => setRow(r.key, { value: e.target.value })}
                      className={cn(FIELD, "text-right tabular")}
                    />
                  </td>
                  <td className="py-1 pr-2 text-right tabular text-muted" data-rate>
                    {rate ? formatRate(rate) : "—"}
                  </td>
                  <td className="py-1">
                    {!readOnly && (
                      <button
                        type="button"
                        aria-label="Remove row"
                        onClick={() =>
                          setRows((rs) => rs.filter((x) => x.key !== r.key))
                        }
                        className="rounded-md p-1.5 text-muted hover:bg-danger-bg hover:text-danger-fg"
                      >
                        <X className="size-3.5" />
                      </button>
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      {!readOnly && (
        <button
          type="button"
          onClick={() => setRows((rs) => [...rs, newOpeningRow()])}
          className="inline-flex items-center gap-1 rounded-md px-2 py-1 text-[12.5px] font-medium text-brand hover:bg-brand-subtle"
        >
          <Plus className="size-3.5" /> Add row
        </button>
      )}
      <p className="text-[12.5px] text-muted">
        Saved total <b className="text-fg">{formatValue(opening.total_value)}</b>.
        The value is what the books use (rate is shown for reference). Saving
        re-posts the {opening.fy_label} opening voucher; Stock-in-Hand opening
        becomes the total of these values.
      </p>
    </Dialog>
  );
}

/** S6: the earliest FY's opening stock, saved as one full set. */
export function OpeningStockDialog({ onClose }: { onClose: () => void }) {
  const opening = useOpeningStock();
  const items = useStockItems();
  if (opening.data && items.data)
    return (
      <OpeningEditor
        opening={opening.data}
        items={items.data.items}
        onClose={onClose}
      />
    );
  const failed = opening.isError || items.isError;
  return (
    <Dialog
      title="Opening stock"
      confirmLabel="Save opening stock"
      onConfirm={() => undefined}
      onClose={onClose}
      disabled
    >
      {failed ? (
        <Notice tone="bad">
          {isNoYear(opening.error)
            ? "Set up a financial year first; opening stock belongs to the earliest year."
            : "Couldn't load opening stock. Close and try again."}
        </Notice>
      ) : (
        <p className="text-[13px] text-muted">Loading…</p>
      )}
    </Dialog>
  );
}
