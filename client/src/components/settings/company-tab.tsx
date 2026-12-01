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
    <Panel
      title="Company profile"
      className="max-w-2xl"
      aside={
        canEdit ? (
          <Button size="sm" variant="outline" onClick={() => setEditing(true)}>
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
