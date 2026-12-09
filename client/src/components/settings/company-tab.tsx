"use client";

import { useState } from "react";
import { Loader2, Pencil, Save } from "lucide-react";

import { ErrorPanel, TableSkeleton } from "@/components/books/page-parts";
import { Field, FIELD, Select } from "@/components/entry/fields";
import { Button } from "@/components/ui/button";
import type { CompanyProfile } from "@/lib/api/types";
import { useCan } from "@/lib/auth/use-can";
import { useCompany, useUpdateCompany } from "@/lib/books-queries";
import {
  companyForm,
  companyPatch,
  REGISTRATION_TYPES,
  type CompanyForm,
} from "@/lib/settings";
import {
  STATE_CODES,
  STATE_SELECT_OPTIONS,
  stateFromGstin,
} from "@/lib/states";
import { cn } from "@/lib/utils";

import { Notice, Panel, ReadRow } from "./parts";

const stateLabel = (code: string) =>
  code ? `${code} · ${STATE_CODES[code] ?? ""}` : "";

export function CompanyTab() {
  const company = useCompany();
  const canEdit = useCan("org:manage");
  const [editing, setEditing] = useState(false);

  if (company.isError)
    return (
      <Panel>
        <ErrorPanel what="the company" onRetry={() => company.refetch()} />
      </Panel>
    );
  if (!company.data) return <TableSkeleton rows={6} />;
  const c = company.data.company;

  if (editing && canEdit)
    return <CompanyEditor company={c} onDone={() => setEditing(false)} />;

  return (
    <div className="space-y-4">
      <Panel
        title="Company profile"
        className="max-w-2xl"
        aside={
          canEdit ? (
            <Button
              size="sm"
              variant="outline"
              onClick={() => setEditing(true)}
            >
              <Pencil className="size-3.5" /> Edit
            </Button>
          ) : null
        }
      >
        <ReadRow label="Name" value={c.name} />
        <ReadRow label="GSTIN" value={c.gstin} />
        <ReadRow label="State" value={stateLabel(c.state_code)} />
        <ReadRow label="PAN" value={c.pan} />
        <ReadRow label="Registration" value={c.registration_type} />
        <ReadRow label="Address" value={c.address} />
        <ReadRow label="PIN code" value={c.pincode} />
        <ReadRow label="Financial year starts" value={c.fy_start} />
      </Panel>
      <GstFrequency company={c} />
      <StockSwitch company={c} />
    </div>
  );
}

const FREQUENCIES = [
  { value: "monthly", label: "Monthly" },
  { value: "quarterly", label: "Quarterly (QRMP)" },
] as const;

/**
 * Plan 0018 C-C1: how the GST page offers periods. Only the picker changes —
 * no data does. Editable with `org:manage`, as the other company fields.
 */
export function GstFrequency({ company }: { company: CompanyProfile }) {
  const canEdit = useCan("org:manage");
  const update = useUpdateCompany();
  const [error, setError] = useState<string | null>(null);
  // companies from before the setting read as monthly
  const current = company.gst_filing_frequency ?? "monthly";
  const label = FREQUENCIES.find((f) => f.value === current)?.label ?? current;

  function change(value: string) {
    if (value === current) return;
    setError(null);
    update.mutate(
      { gst_filing_frequency: value as "monthly" | "quarterly" },
      {
        onSuccess: (o) => o.kind === "refused" && setError(o.message),
      },
    );
  }

  return (
    <Panel title="GST filing" className="max-w-2xl">
      {canEdit ? (
        <Field label="GST filing frequency">
          <Select
            name="gst_filing_frequency"
            value={current}
            onChange={change}
            options={FREQUENCIES.map((f) => ({ value: f.value, label: f.label }))}
            disabled={update.isPending}
          />
        </Field>
      ) : (
        <ReadRow label="GST filing frequency" value={label} />
      )}
      <p className="pt-2 text-[13px] text-muted">
        Decides whether the GST page offers months or quarters (Apr–Jun, Jul–Sep,
        Oct–Dec, Jan–Mar). No figures change.
      </p>
      {error && <Notice tone="bad">{error}</Notice>}
    </Panel>
  );
}

/**
 * Plan 0013 D2: the stock feature switch (K2 `stock_enabled`). Turning it
 * off is confirmed first; data is kept either way.
 */
export function StockSwitch({ company }: { company: CompanyProfile }) {
  const canEdit = useCan("org:manage");
  const update = useUpdateCompany();
  const [confirming, setConfirming] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const on = company.stock_enabled;

  function apply(stock_enabled: boolean) {
    setError(null);
    update.mutate(
      { stock_enabled },
      {
        onSuccess: (o) =>
          o.kind === "refused" ? setError(o.message) : setConfirming(false),
      },
    );
  }

  return (
    <Panel
      title="Stock items"
      className="max-w-2xl"
      aside={
        canEdit && !confirming ? (
          <Button
            size="sm"
            variant="outline"
            disabled={update.isPending}
            onClick={() => (on ? setConfirming(true) : apply(true))}
          >
            {update.isPending && <Loader2 className="size-4 animate-spin" />}
            {on ? "Turn off" : "Turn on"}
          </Button>
        ) : null
      }
    >
      <ReadRow label="Stock items" value={on ? "On" : "Off"} />
      <p className="pt-2 text-[13px] text-muted">
        {on
          ? "Items, quantities and stock value are kept for this company."
          : "Stock items are hidden for this company."}
      </p>
      {confirming && (
        <div className="mt-3 space-y-2 rounded-lg bg-surface-muted px-4 py-3">
          <p className="text-[13px] text-fg">
            Turn stock off? Stock items, New entry &ldquo;With items&rdquo; and
            the inbox item step are hidden. Existing stock stays valued and is
            carried at year end. You can turn it back on any time.
          </p>
          <div className="flex justify-end gap-2">
            <Button
              size="sm"
              variant="outline"
              disabled={update.isPending}
              onClick={() => setConfirming(false)}
            >
              Keep on
            </Button>
            <Button
              size="sm"
              variant="danger"
              disabled={update.isPending}
              onClick={() => apply(false)}
            >
              {update.isPending && <Loader2 className="size-4 animate-spin" />}
              Turn stock off
            </Button>
          </div>
        </div>
      )}
      {error && <Notice tone="bad">{error}</Notice>}
    </Panel>
  );
}

/** K2: sends only the changed keys; a 409/422 `detail` stays on the form. */
function CompanyEditor({
  company,
  onDone,
}: {
  company: CompanyProfile;
  onDone: () => void;
}) {
  const update = useUpdateCompany();
  const [form, setForm] = useState<CompanyForm>(() => companyForm(company));
  const [error, setError] = useState<string | null>(null);
  const gstinState = stateFromGstin(form.gstin);

  const set = (patch: Partial<CompanyForm>) =>
    setForm((f) => ({ ...f, ...patch }));

  function submit(e: React.FormEvent) {
    e.preventDefault();
    if (!form.name.trim()) return setError("The company needs a name.");
    const patch = companyPatch(company, form);
    if (Object.keys(patch).length === 0) return onDone();
    setError(null);
    update.mutate(patch, {
      onSuccess: (outcome) =>
        outcome.kind === "refused" ? setError(outcome.message) : onDone(),
    });
  }

  return (
    <Panel title="Edit company profile" className="max-w-2xl">
      <form onSubmit={submit} className="grid gap-3 sm:grid-cols-2">
        <Field label="Company / trade name" className="sm:col-span-2">
          <input
            name="name"
            value={form.name}
            maxLength={200}
            onChange={(e) => set({ name: e.target.value })}
            className={FIELD}
          />
        </Field>
        <Field label="GSTIN">
          <input
            name="gstin"
            value={form.gstin}
            maxLength={15}
            placeholder="29AAAAA0000A1ZY"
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
        <Field label="PAN">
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
            onChange={(registration_type) => set({ registration_type })}
            placeholder="Select…"
            options={REGISTRATION_TYPES.map((r) => ({ value: r, label: r }))}
          />
        </Field>
        <Field label="Address" className="sm:col-span-2">
          <input
            name="address"
            value={form.address}
            onChange={(e) => set({ address: e.target.value })}
            className={FIELD}
          />
        </Field>
        <Field label="PIN code">
          <input
            name="pincode"
            value={form.pincode}
            inputMode="numeric"
            maxLength={6}
            onChange={(e) => set({ pincode: e.target.value })}
            className={cn(FIELD, "tabular")}
          />
        </Field>
        {company.has_posted_vouchers && (
          <div className="sm:col-span-2">
            <Notice>
              Vouchers are posted, so the state can no longer change (it decides
              place of supply on them).
            </Notice>
          </div>
        )}
        {error && (
          <div className="sm:col-span-2">
            <Notice tone="bad">{error}</Notice>
          </div>
        )}
        <div className="flex justify-end gap-2 sm:col-span-2">
          <Button type="button" variant="outline" size="sm" onClick={onDone}>
            Cancel
          </Button>
          <Button type="submit" size="sm" disabled={update.isPending}>
            {update.isPending ? (
              <Loader2 className="size-4 animate-spin" />
            ) : (
              <Save className="size-4" />
            )}
            Save
          </Button>
        </div>
      </form>
    </Panel>
  );
}
