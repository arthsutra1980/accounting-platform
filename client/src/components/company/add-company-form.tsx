"use client";

import { useState } from "react";
import { Loader2 } from "lucide-react";

import { Field, FIELD, Select } from "@/components/entry/fields";
import { Notice } from "@/components/settings/parts";
import { Button } from "@/components/ui/button";
import * as auth from "@/lib/api/auth";
import type { CreateCompanyResult } from "@/lib/api/auth-types";
import { ApiError } from "@/lib/api/errors";
import {
  newCompanyForm,
  newCompanyProblem,
  resolveNewCompany,
  toCreateInput,
  type NewCompanyForm,
} from "@/lib/new-company";
import { FILING_FREQUENCIES } from "@/lib/settings";
import { STATE_CODES, STATE_SELECT_OPTIONS } from "@/lib/states";
import { cn } from "@/lib/utils";

const MONTHS = [
  "January",
  "February",
  "March",
  "April",
  "May",
  "June",
  "July",
  "August",
  "September",
  "October",
  "November",
  "December",
].map((label, i) => ({ value: String(i + 1).padStart(2, "0"), label }));

/** Ten years back (for books being brought across) to next year. */
function yearOptions() {
  const now = new Date().getFullYear();
  return Array.from({ length: 12 }, (_, i) => {
    const y = String(now + 1 - i);
    return { value: y, label: y };
  });
}

/** A server refusal says why (409/422 `detail`); anything else is generic. */
function refusalText(err: unknown): string {
  if (!(err instanceof ApiError))
    return "Couldn't create the company. Please try again.";
  return (err.status === 409 || err.status === 422) &&
    typeof err.detail === "string"
    ? err.detail
    : err.message;
}

/**
 * Plan 0020: the one company form (onboarding's first company and Add company).
 * The GSTIN sets the state, suggests the PAN and decides which registration
 * types are possible.
 */
export function AddCompanyForm({
  orgId,
  onCreated,
  submitLabel,
  onCancel,
  onBusyChange,
}: {
  orgId: string;
  onCreated: (result: CreateCompanyResult, name: string) => unknown;
  submitLabel: string;
  onCancel?: () => void;
  onBusyChange?: (busy: boolean) => void;
}) {
  const [form, setForm] = useState<NewCompanyForm>(newCompanyForm);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusyState] = useState(false);
  const shown = resolveNewCompany(form);
  const registered = !!shown.gstin;
  const [fyYear, fyMonth] = form.fy_start.split("-");

  const set = (patch: Partial<NewCompanyForm>) => {
    setError(null);
    setForm((f) => ({ ...f, ...patch }));
  };
  const setBusy = (next: boolean) => {
    setBusyState(next);
    onBusyChange?.(next);
  };

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (busy) return;
    const input = toCreateInput(form);
    const problem = newCompanyProblem(input);
    if (problem) return setError(problem);
    setError(null);
    setBusy(true);
    let result: CreateCompanyResult;
    try {
      result = await auth.createCompany(orgId, input);
    } catch (err) {
      setError(refusalText(err));
      setBusy(false);
      return;
    }
    await onCreated(result, input.name);
    setBusy(false);
  }

  return (
    <form onSubmit={submit} noValidate className="grid gap-3 sm:grid-cols-2">
      <Field label="Company / trade name" className="sm:col-span-2">
        <input
          name="name"
          autoFocus
          value={form.name}
          maxLength={200}
          placeholder="Sunrise Electronics Pvt Ltd"
          onChange={(e) => set({ name: e.target.value })}
          className={FIELD}
        />
      </Field>
      <Field label="GSTIN (leave blank if unregistered)">
        <input
          name="gstin"
          value={form.gstin}
          maxLength={15}
          placeholder="27AAPFU0939F1ZV"
          onChange={(e) => set({ gstin: e.target.value.toUpperCase() })}
          className={cn(FIELD, "font-mono uppercase")}
        />
      </Field>
      {registered ? (
        <Field label="State (from the GSTIN)">
          <input
            name="state_code"
            readOnly
            value={
              shown.state_code
                ? `${shown.state_code} · ${STATE_CODES[shown.state_code]}`
                : ""
            }
            className={cn(FIELD, "bg-surface-muted")}
          />
        </Field>
      ) : (
        <Field label="State">
          <Select
            name="state_code"
            value={form.state_code}
            onChange={(state_code) => set({ state_code })}
            placeholder="Select…"
            options={STATE_SELECT_OPTIONS}
          />
        </Field>
      )}
      <Field label="PAN">
        <input
          name="pan"
          value={shown.pan}
          maxLength={10}
          placeholder="AAPFU0939F"
          onChange={(e) => set({ pan: e.target.value.toUpperCase() })}
          className={cn(FIELD, "font-mono uppercase")}
        />
      </Field>
      <div>
        <Field label="Registration">
          <select
            name="registration_type"
            value={shown.registration_type}
            onChange={(e) =>
              set({
                registration: e.target.value as NewCompanyForm["registration"],
              })
            }
            className={FIELD}
          >
            <option value="Regular" disabled={!registered}>
              Regular
            </option>
            <option value="Composition" disabled={!registered}>
              Composition
            </option>
            <option value="Unregistered" disabled={registered}>
              Unregistered
            </option>
          </select>
        </Field>
        {!registered && (
          <p className="mt-1 text-[12px] text-muted">
            Regular or Composition needs a GSTIN.
          </p>
        )}
      </div>
      {registered && (
        <fieldset className="sm:col-span-2">
          <legend className="mb-1 text-[12px] font-medium text-muted">
            GST filing
          </legend>
          <div className="flex flex-wrap gap-4 text-[13.5px] text-fg">
            {FILING_FREQUENCIES.map((f) => (
              <label key={f.value} className="flex items-center gap-1.5">
                <input
                  type="radio"
                  name="gst_filing_frequency"
                  value={f.value}
                  checked={form.gst_filing_frequency === f.value}
                  onChange={() => set({ gst_filing_frequency: f.value })}
                />
                {f.label}
              </label>
            ))}
          </div>
        </fieldset>
      )}
      <Field label="Financial year starts (1st of)">
        <Select
          name="fy_month"
          value={fyMonth}
          onChange={(m) => set({ fy_start: `${fyYear}-${m}-01` })}
          options={MONTHS}
        />
      </Field>
      <Field label="Year">
        <Select
          name="fy_year"
          value={fyYear}
          onChange={(y) => set({ fy_start: `${y}-${fyMonth}-01` })}
          options={yearOptions()}
        />
      </Field>
      <label className="flex items-center gap-2 text-[13.5px] text-fg sm:col-span-2">
        <input
          type="checkbox"
          name="stock_enabled"
          checked={form.stock_enabled}
          onChange={(e) => set({ stock_enabled: e.target.checked })}
        />
        Keep stock items and quantities
      </label>
      {error && (
        <div className="sm:col-span-2">
          <Notice tone="bad">{error}</Notice>
        </div>
      )}
      <div className="flex justify-end gap-2 pt-1 sm:col-span-2">
        {onCancel && (
          <Button
            type="button"
            variant="outline"
            size="sm"
            disabled={busy}
            onClick={onCancel}
          >
            Cancel
          </Button>
        )}
        <Button
          type="submit"
          size="sm"
          disabled={busy}
          className={cn(!onCancel && "w-full")}
        >
          {busy && <Loader2 className="size-4 animate-spin" />}
          {submitLabel}
        </Button>
      </div>
    </form>
  );
}
