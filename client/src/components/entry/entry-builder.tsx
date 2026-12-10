"use client";

import { useState } from "react";

import { SetUpBooksHint } from "@/components/settings/books-hints";
import {
  GST_RATES,
  type EntryType,
  type Ledger,
  type NoteBalance,
  type Voucher,
} from "@/lib/api/types";
import { defaultFinancialYear } from "@/lib/books";
import {
  useEntryPreview,
  useFinancialYears,
  useLedgers,
  useOriginalVoucher,
  useSupplierParties,
} from "@/lib/books-queries";
import {
  defaultEntryDate,
  emptyEntryForm,
  cessProblem,
  ENTRY_TYPES,
  invoiceFieldProblem,
  isNoteType,
  ledgersForSlot,
  MAX_INVOICE_NO,
  NOTE_ENTRY_TYPES,
  noteFieldProblem,
  postRequirement,
  reverseChargeShown,
  switchMode,
  toEntryIntent,
  type EntryForm,
} from "@/lib/entry";
import {
  amountFromOriginal,
  applyOriginal,
  itemRowsFromOriginal,
  NOTE_PARTY_LABEL,
} from "@/lib/entry-note";
import { cn, todayIso } from "@/lib/utils";

import { EntryPreviewPanel, postBlocked } from "./entry-preview";
import { Field, FIELD, Select } from "./fields";
import { ItemLines } from "./item-lines";
import { LedgerPicker } from "./ledger-picker";
import { NoteFields } from "./note-fields";
import { ReverseChargeField } from "./reverse-charge";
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
  allowItems = false,
  allowNotes = false,
  initialAgainstId = "",
  onSaved,
}: {
  compact?: boolean;
  initialType?: EntryType;
  /**
   * Sales/Purchase may switch to "With items" (S5, plan 0012) — the full page
   * only, and only while the company has stock on. Quick voucher never does.
   */
  allowItems?: boolean;
  /**
   * Credit / Debit note tabs (plan 0018 B4) — the full page only: they need the
   * original-invoice picker and the remaining-balance panel.
   */
  allowNotes?: boolean;
  /** open on a note type already linked to this posted invoice (voucher detail action) */
  initialAgainstId?: string;
  /** after a save, before navigating to the voucher (the modal closes) */
  onSaved?: () => void;
}) {
  const years = useFinancialYears();
  const ledgers = useLedgers();
  const today = todayIso();
  const fy = defaultFinancialYear(years.data ?? [], today);

  // the date follows the FY until the user picks one
  const [form, setForm] = useState<EntryForm>(() => ({
    ...emptyEntryForm(initialType, ""),
    againstVoucherId: isNoteType(initialType) ? initialAgainstId : "",
    // an invoice you issue a note for most often is a return
    noteReason: isNoteType(initialType) && initialAgainstId ? "return" : "",
  }));
  // the original whose fields the form was last pre-filled from
  const [prefilled, setPrefilled] = useState("");
  const date = form.date || defaultEntryDate(fy, today);
  // stock turned off mid-edit: back to amount only (never send items)
  const current = allowItems
    ? { ...form, date }
    : { ...switchMode(form, "amount"), date };
  const note = isNoteType(current.type);
  const original = useOriginalVoucher(note ? current.againstVoucherId : "");
  const intent = toEntryIntent(current, fy?.id ?? null);
  const preview = useEntryPreview(intent);
  // plan 0018 A6: a Regular supplier needs the invoice no. + date to post
  const parties = useSupplierParties(
    fy?.id ?? null,
    current.type === "purchase" && !!current.partyLedgerId
  );
  const supplier = parties.data?.suppliers.find(
    (p) => p.ledger_id === current.partyLedgerId
  );
  const postNeeds = postRequirement(current, supplier);
  const invoiceProblem =
    current.type === "sales" || current.type === "purchase"
      ? invoiceFieldProblem(current)
      : null;

  const originalData =
    original.data && original.data.id === current.againstVoucherId
      ? original.data
      : undefined;
  // pre-fill from the picked original once it has loaded (once per original)
  if (
    note &&
    originalData &&
    ledgers.data &&
    prefilled !== originalData.id
  ) {
    setPrefilled(originalData.id);
    setForm((f) => applyOriginal(f, originalData, ledgers.data!, allowItems));
  }
  const noteProblem = note ? noteFieldProblem(current) : null;
  const cessIssue = cessProblem(current);
  const previewBalance =
    preview.data?.kind === "preview" ? preview.data.preview.note_balance : null;
  const balance = previewBalance ?? originalData?.note_balance;

  const set = (patch: Partial<EntryForm>) =>
    setForm((f) => ({ ...f, ...patch }));
  const pickType = (type: EntryType) => {
    setPrefilled("");
    setForm((f) => ({
      ...emptyEntryForm(type, f.date),
      narration: f.narration,
      cashBankLedgerId: f.cashBankLedgerId,
      // Sales ↔ Purchase keeps "With items" (with fresh rows)
      mode: type === "sales" || type === "purchase" ? f.mode : "amount",
    }));
  };
  const pickOriginal = (id: string) => {
    setPrefilled("");
    set({ againstVoucherId: id });
  };
  // "With items" is for returns only: a reason change can flip the mode
  const pickReason = (noteReason: EntryForm["noteReason"]) =>
    setForm((f) => {
      const next = { ...f, noteReason };
      if (!originalData) return noteReason === "return" ? next : switchMode(next, "amount");
      const wantItems =
        allowItems &&
        noteReason === "return" &&
        (originalData.items ?? []).length > 0;
      if (wantItems === (f.mode === "items")) return next;
      return applyOriginal(next, originalData, ledgers.data ?? [], allowItems);
    });
  const setMode = (mode: EntryForm["mode"]) =>
    setForm((f) => {
      const next = switchMode(f, mode);
      if (!isNoteType(f.type) || !originalData || next === f) return next;
      return mode === "items"
        ? { ...next, items: itemRowsFromOriginal(originalData) }
        : { ...next, ...amountFromOriginal(originalData, next.gstRate) };
    });

  if (years.isSuccess && !fy) return <SetUpBooksHint what="yet" />;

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
        {[...ENTRY_TYPES, ...(allowNotes ? NOTE_ENTRY_TYPES : [])].map(
          ({ type, label }) => (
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
          )
        )}
      </div>

      {ledgers.isSuccess && noParties(form, all) && (
        <p className="rounded-lg border border-border bg-brand-tint px-4 py-3 text-[13px] text-fg">
          <b>Heads up:</b> this business has no{" "}
          {form.type === "sales" ||
          form.type === "receipt" ||
          form.type === "credit_note"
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
            allowItems={allowItems}
            setMode={setMode}
            noteProps={{
              original: originalData,
              balance,
              onPickOriginal: pickOriginal,
              onReason: pickReason,
            }}
            minDate={fy?.start_date ?? undefined}
            maxDate={fy?.end_date ?? undefined}
            postNeeds={postNeeds}
            reverseCharge={
              current.type === "purchase"
                ? reverseChargeShown(current, supplier)
                : current.type === "debit_note"
                  ? (originalData?.reverse_charge ??
                    (preview.data?.kind === "preview"
                      ? preview.data.preview.tax?.reverse_charge
                      : undefined) ??
                    false)
                  : false
            }
          />
          {invoiceProblem && (
            <p role="alert" className="text-[13px] text-danger-fg">
              {invoiceProblem}
            </p>
          )}
          {noteProblem && (
            <p role="alert" className="text-[13px] text-danger-fg">
              {noteProblem}
            </p>
          )}
          {cessIssue && (
            <p role="alert" className="text-[13px] text-danger-fg">
              {cessIssue}
            </p>
          )}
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
              postNeeds={postNeeds}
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
  allowItems,
  setMode,
  noteProps,
  minDate,
  maxDate,
  postNeeds,
  reverseCharge,
}: {
  form: EntryForm;
  ledgers: Ledger[];
  set: (patch: Partial<EntryForm>) => void;
  allowItems: boolean;
  setMode: (mode: EntryForm["mode"]) => void;
  noteProps: {
    original: Voucher | undefined;
    balance: NoteBalance | null | undefined;
    onPickOriginal: (id: string) => void;
    onReason: (reason: EntryForm["noteReason"]) => void;
  };
  minDate?: string;
  maxDate?: string;
  /** Save & post is blocked until the invoice no. + date are filled */
  postNeeds?: string | null;
  /** purchase / debit note: what the "Reverse charge" box shows (E-C3) */
  reverseCharge: boolean;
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
  // plan 0018 E-C3: optional ad-valorem cess on a money-only entry
  const cessField = (
    <Field label="Cess % (optional)" className="sm:col-span-2">
      <input
        type="text"
        inputMode="decimal"
        name="cessRate"
        value={form.cessRate}
        placeholder="No cess"
        onChange={(e) => set({ cessRate: e.target.value })}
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
      // a new supplier pre-ticks reverse charge from its own default again
      onChange={(partyLedgerId) => set({ partyLedgerId, reverseCharge: null })}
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

  const withItems = allowItems && form.mode === "items";
  if (t === "credit_note" || t === "debit_note") {
    const canItems = allowItems && form.noteReason === "return";
    return (
      <div className="grid gap-3 sm:grid-cols-2">
        {canItems && (
          <div
            role="group"
            aria-label="Entry mode"
            className="flex gap-1 rounded-lg bg-surface-muted p-1 sm:col-span-2"
          >
            {(
              [
                ["amount", "Amount only"],
                ["items", "Return items"],
              ] as const
            ).map(([mode, label]) => (
              <button
                key={mode}
                type="button"
                data-mode={mode}
                aria-pressed={form.mode === mode}
                onClick={() => setMode(mode)}
                className={cn(
                  "flex-1 rounded-md px-2 py-1 text-[12.5px] font-medium",
                  form.mode === mode
                    ? "bg-surface text-fg shadow-[var(--shadow-card)]"
                    : "text-muted hover:text-fg"
                )}
              >
                {label}
              </button>
            ))}
          </div>
        )}
        <LedgerPicker
          label={NOTE_PARTY_LABEL[t] ?? "Party"}
          slot="party"
          type={t}
          ledgers={ledgers}
          value={form.partyLedgerId}
          // another party's invoice can't stay linked
          onChange={(partyLedgerId) => {
            if (partyLedgerId !== form.partyLedgerId)
              noteProps.onPickOriginal("");
            set({ partyLedgerId });
          }}
        />
        {dateField}
        <NoteFields
          form={form}
          set={set}
          onPickOriginal={noteProps.onPickOriginal}
          onReason={noteProps.onReason}
          original={noteProps.original}
          balance={noteProps.balance}
          maxDate={maxDate}
        />
        {canItems && withItems ? (
          <ItemLines rows={form.items} onChange={(items) => set({ items })} />
        ) : (
          <>
            {moneyField("Taxable value (₹)", "taxableValue")}
            <Field label="GST rate">
              <Select
                name="gstRate"
                value={form.gstRate}
                onChange={(v) => set({ gstRate: v as EntryForm["gstRate"] })}
                options={RATES}
              />
            </Field>
            {cessField}
          </>
        )}
        {t === "debit_note" && (
          <ReverseChargeField
            checked={reverseCharge}
            readOnly
            hint={
              form.againstVoucherId
                ? "Follows the original invoice."
                : "Decided by the server for a note without a linked invoice."
            }
          />
        )}
        {!form.againstVoucherId && (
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
        )}
        {narrationField}
      </div>
    );
  }
  if (t === "sales" || t === "purchase")
    return (
      <div className="grid gap-3 sm:grid-cols-2">
        {allowItems && (
          <div
            role="group"
            aria-label="Entry mode"
            className="flex gap-1 rounded-lg bg-surface-muted p-1 sm:col-span-2"
          >
            {(
              [
                ["amount", "Amount only"],
                ["items", "With items"],
              ] as const
            ).map(([mode, label]) => (
              <button
                key={mode}
                type="button"
                data-mode={mode}
                aria-pressed={form.mode === mode}
                onClick={() => setMode(mode)}
                className={cn(
                  "flex-1 rounded-md px-2 py-1 text-[12.5px] font-medium",
                  form.mode === mode
                    ? "bg-surface text-fg shadow-[var(--shadow-card)]"
                    : "text-muted hover:text-fg"
                )}
              >
                {label}
              </button>
            ))}
          </div>
        )}
        {party(t === "sales" ? "Customer" : "Supplier")}
        {dateField}
        {withItems ? (
          <ItemLines rows={form.items} onChange={(items) => set({ items })} />
        ) : (
          <>
            {moneyField("Taxable value (₹)", "taxableValue")}
            <Field label="GST rate">
              <Select
                name="gstRate"
                value={form.gstRate}
                onChange={(v) => set({ gstRate: v as EntryForm["gstRate"] })}
                options={RATES}
              />
            </Field>
            {cessField}
          </>
        )}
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
        {t === "purchase" ? (
          <>
            <ReverseChargeField
              checked={reverseCharge}
              onChange={(reverseCharge) => set({ reverseCharge })}
            />
            <Field label="Supplier invoice no.">
              <input
                type="text"
                name="partyInvoiceNo"
                value={form.partyInvoiceNo}
                maxLength={MAX_INVOICE_NO + 8}
                placeholder="As printed on the bill"
                onChange={(e) => set({ partyInvoiceNo: e.target.value })}
                className={FIELD}
              />
            </Field>
            <Field label="Invoice date">
              <input
                type="date"
                name="partyInvoiceDate"
                value={form.partyInvoiceDate}
                max={form.date || maxDate}
                onChange={(e) => set({ partyInvoiceDate: e.target.value })}
                className={FIELD}
              />
            </Field>
            {postNeeds && (
              <p
                data-post-needs
                className="text-[12.5px] text-warning-fg sm:col-span-2"
              >
                {postNeeds}. You can still save a draft.
              </p>
            )}
          </>
        ) : (
          <Field label="External invoice no. (optional)" className="sm:col-span-2">
            <input
              type="text"
              name="externalInvoiceNo"
              value={form.externalInvoiceNo}
              maxLength={MAX_INVOICE_NO + 8}
              placeholder="Only if another billing system issued the invoice"
              onChange={(e) => set({ externalInvoiceNo: e.target.value })}
              className={FIELD}
            />
          </Field>
        )}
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
