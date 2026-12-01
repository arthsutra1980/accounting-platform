"use client";

import Link from "next/link";
import { useState } from "react";

import { GST_RATES, type EntryType, type Ledger } from "@/lib/api/types";
import { defaultFinancialYear } from "@/lib/books";
import {
  useEntryPreview,
  useFinancialYears,
  useLedgers,
} from "@/lib/books-queries";
import {
  defaultEntryDate,
  emptyEntryForm,
  ENTRY_TYPES,
  ledgersForSlot,
  toEntryIntent,
  type EntryForm,
} from "@/lib/entry";
import { cn, todayIso } from "@/lib/utils";

import { EntryPreviewPanel, postBlocked } from "./entry-preview";
import { Field, FIELD, Select } from "./fields";
import { LedgerPicker } from "./ledger-picker";
import { SaveActions } from "./save-actions";

const PLACES = [
  { value: "auto", label: "Auto (party state)" },
  { value: "intra", label: "Same state (CGST+SGST)" },
  { value: "inter", label: "Other state (IGST)" },
];
const RATES = GST_RATES.map((r) => ({ value: r, label: `${r}%` }));

/**
 * The guided New entry builder (plan 0009), used full-page and in the
 * ⚡ Quick voucher modal (`compact`). It sends the user's intent; the engine
 * composes the lines shown on the right (ADR-0027).
 */
export function EntryBuilder({
  compact = false,
  initialType = "sales",
  onSaved,
}: {
  compact?: boolean;
  initialType?: EntryType;
  /** after a save, before navigating to the voucher (the modal closes) */
  onSaved?: () => void;
}) {
  const years = useFinancialYears();
  const ledgers = useLedgers();
  const today = todayIso();
  const fy = defaultFinancialYear(years.data ?? [], today);

  // the date follows the FY until the user picks one
  const [form, setForm] = useState<EntryForm>(() =>
    emptyEntryForm(initialType, "")
  );
  const date = form.date || defaultEntryDate(fy, today);
  const current = { ...form, date };
  const intent = toEntryIntent(current, fy?.id ?? null);
  const preview = useEntryPreview(intent);

  const set = (patch: Partial<EntryForm>) =>
    setForm((f) => ({ ...f, ...patch }));
  const pickType = (type: EntryType) =>
    setForm((f) => ({
      ...emptyEntryForm(type, f.date),
      narration: f.narration,
      cashBankLedgerId: f.cashBankLedgerId,
    }));

  if (years.isSuccess && !fy)
    return (
      <p className="rounded-lg bg-surface-muted px-4 py-3 text-[13px] text-muted">
        This company has no financial year yet. Create one on the{" "}
        <Link href="/books/trial-balance" className="font-medium text-brand">
          Trial balance
        </Link>{" "}
        page, then come back to record an entry.
      </p>
    );

  const all: Ledger[] = ledgers.data ?? [];
  const refusal =
    preview.data?.kind === "refused" && !preview.settling
      ? preview.data.message
      : null;

  return (
    <div className="space-y-4">
      <div
        className="flex flex-wrap gap-1.5"
        role="group"
        aria-label="Entry type"
      >
        {ENTRY_TYPES.map(({ type, label }) => (
          <button
            key={type}
            type="button"
            data-entry-type={type}
            onClick={() => pickType(type)}
            aria-pressed={form.type === type}
            className={cn(
              "rounded-full border px-3 py-1 text-[13px] font-medium transition-colors",
              form.type === type
                ? "border-brand bg-brand-subtle text-brand-subtle-fg"
                : "border-border bg-surface text-muted hover:text-fg"
            )}
          >
            {label}
          </button>
        ))}
      </div>

      {ledgers.isSuccess && noParties(form, all) && (
        <p className="rounded-lg border border-border bg-brand-tint px-4 py-3 text-[13px] text-fg">
          <b>Heads up:</b> this business has no{" "}
          {form.type === "sales" || form.type === "receipt"
            ? "customers"
            : "suppliers"}{" "}
          yet. Add one with <b>＋ New ledger</b> under the picker.
        </p>
      )}

      <div
        className={cn(
          "grid gap-5",
          compact
            ? "md:grid-cols-2"
            : "lg:grid-cols-[minmax(300px,1fr)_minmax(320px,1fr)]"
        )}
      >
        <div className="space-y-3 rounded-[var(--radius)] border border-border bg-surface p-4">
          <TypeFields
            form={current}
            ledgers={all}
            set={set}
            minDate={fy?.start_date ?? undefined}
            maxDate={fy?.end_date ?? undefined}
          />
          {refusal && (
            <p role="alert" className="text-[13px] text-danger-fg">
              {refusal}
            </p>
          )}
        </div>
        <div className="min-w-0">
          <h3 className="mb-2 font-display text-[15px] font-semibold">
            Entry preview
          </h3>
          <div className="rounded-[var(--radius)] border border-border bg-surface p-4">
            <EntryPreviewPanel
              outcome={preview.data}
              incomplete={!intent}
              loading={preview.settling}
            />
          </div>
          <div className="mt-3">
            <SaveActions
              intent={intent}
              ready={
                !preview.settling &&
                preview.data?.kind === "preview" &&
                preview.data.preview.balanced
              }
              postBlocked={
                preview.data?.kind === "preview" &&
                postBlocked(preview.data.preview)
              }
              onSaved={onSaved}
            />
          </div>
        </div>
      </div>
    </div>
  );
}

/** The type's party picker would be empty (paying an expense needs no party). */
const noParties = (form: EntryForm, ledgers: Ledger[]) =>
  !(form.type === "payment" && form.payTo === "expense") &&
  ledgersForSlot(ledgers, form.type, "party").length === 0;

function TypeFields({
  form,
  ledgers,
  set,
  minDate,
  maxDate,
}: {
  form: EntryForm;
  ledgers: Ledger[];
  set: (patch: Partial<EntryForm>) => void;
  minDate?: string;
  maxDate?: string;
}) {
  const t = form.type;
  const dateField = (
    <Field label="Date">
      <input
        type="date"
        name="date"
        value={form.date}
        min={minDate}
        max={maxDate}
        onChange={(e) => set({ date: e.target.value })}
        className={FIELD}
      />
    </Field>
  );
  const narrationField = (
    <Field label="Narration" className="sm:col-span-2">
      <input
        type="text"
        name="narration"
        value={form.narration}
        placeholder="Short description"
        onChange={(e) => set({ narration: e.target.value })}
        className={FIELD}
      />
    </Field>
  );
  const moneyField = (label: string, key: "taxableValue" | "amount") => (
    <Field label={label}>
      <input
        type="text"
        inputMode="decimal"
        name={key}
        value={form[key]}
        placeholder="0.00"
        onChange={(e) => set({ [key]: e.target.value })}
        className={cn(FIELD, "tabular")}
      />
    </Field>
  );
  const party = (label: string) => (
    <LedgerPicker
      label={label}
      slot="party"
      type={t}
      ledgers={ledgers}
      value={form.partyLedgerId}
      onChange={(partyLedgerId) => set({ partyLedgerId })}
    />
  );
  const cashBank = (label: string) => (
    <LedgerPicker
      label={label}
      slot="cashBank"
      type={t}
      ledgers={ledgers}
      value={form.cashBankLedgerId}
      onChange={(cashBankLedgerId) => set({ cashBankLedgerId })}
    />
  );

  if (t === "sales" || t === "purchase")
    return (
      <div className="grid gap-3 sm:grid-cols-2">
        {party(t === "sales" ? "Customer" : "Supplier")}
        {dateField}
        {moneyField("Taxable value (₹)", "taxableValue")}
        <Field label="GST rate">
          <Select
            name="gstRate"
            value={form.gstRate}
            onChange={(v) => set({ gstRate: v as EntryForm["gstRate"] })}
            options={RATES}
          />
        </Field>
        <Field label="Place of supply" className="sm:col-span-2">
          <Select
            name="placeOfSupply"
            value={form.placeOfSupply}
            onChange={(v) =>
              set({ placeOfSupply: v as EntryForm["placeOfSupply"] })
            }
            options={PLACES}
          />
        </Field>
        {narrationField}
      </div>
    );

  if (t === "receipt")
    return (
      <div className="grid gap-3 sm:grid-cols-2">
        {party("From customer")}
        {cashBank("Into (cash / bank)")}
        {dateField}
        {moneyField("Amount (₹)", "amount")}
        {narrationField}
      </div>
    );

  return (
    <div className="grid gap-3 sm:grid-cols-2">
      <Field label="Pay">
        <Select
          name="payTo"
          value={form.payTo}
          onChange={(v) => set({ payTo: v as EntryForm["payTo"] })}
          options={[
            { value: "party", label: "A supplier" },
            { value: "expense", label: "An expense" },
          ]}
        />
      </Field>
      {form.payTo === "expense" ? (
        <LedgerPicker
          label="To"
          slot="expense"
          type={t}
          ledgers={ledgers}
          value={form.expenseLedgerId}
          onChange={(expenseLedgerId) => set({ expenseLedgerId })}
        />
      ) : (
        party("To")
      )}
      {cashBank("From (cash / bank)")}
      {dateField}
      {moneyField("Amount (₹)", "amount")}
      {narrationField}
    </div>
  );
}
