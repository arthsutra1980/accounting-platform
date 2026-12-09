"use client";

import { useEffect, useState } from "react";

import { NoteBalanceView } from "@/components/books/note-balance";
import type {
  EntryType,
  NoteBalance,
  Voucher,
} from "@/lib/api/types";
import { useVouchers, useVoucherTypes } from "@/lib/books-queries";
import { NOTE_REASONS, type EntryForm } from "@/lib/entry";
import {
  hasBalance,
  originalCandidates,
  originalTypeCode,
} from "@/lib/entry-note";
import { cn, formatDisplayDate } from "@/lib/utils";

import { Field, FIELD, Select } from "./fields";

const MAX_NO = 32;

/**
 * The credit / debit note fields (plan 0018 B4): the original invoice (picked
 * from the party's posted Sales/Purchase, or typed), the reason, and for a
 * debit note the supplier's own credit note no./date. `original` is the linked
 * invoice once loaded; `balance` is what the server says is left on it.
 */
export function NoteFields({
  form,
  set,
  onPickOriginal,
  onReason,
  original,
  balance,
  maxDate,
}: {
  form: EntryForm;
  set: (patch: Partial<EntryForm>) => void;
  /** a voucher id, or "" to unlink */
  onPickOriginal: (id: string) => void;
  onReason: (reason: EntryForm["noteReason"]) => void;
  original: Voucher | undefined;
  balance: NoteBalance | null | undefined;
  maxDate?: string;
}) {
  const type: EntryType = form.type;
  const credit = type === "credit_note";
  const [search, setSearch] = useState("");
  const [term, setTerm] = useState("");
  useEffect(() => {
    const t = setTimeout(() => setTerm(search.trim()), 300);
    return () => clearTimeout(t);
  }, [search]);
  const list = useVouchers("posted", term);
  const types = useVoucherTypes();
  const code = originalTypeCode(type);
  const typeCodeById = new Map((types.data ?? []).map((t) => [t.id, t.code]));
  let candidates = originalCandidates(
    list.data ?? [],
    typeCodeById,
    type,
    form.partyLedgerId
  );
  // the linked original stays selectable while a search narrows the list
  if (original && !candidates.some((v) => v.id === original.id))
    candidates = [original, ...candidates];
  const label = (v: Voucher) =>
    [
      v.number ?? "—",
      formatDisplayDate(v.date) || v.date,
      v.invoice_no && v.invoice_no !== v.number ? v.invoice_no : null,
    ]
      .filter(Boolean)
      .join(" · ");
  const noun = credit ? "sales invoice" : "purchase invoice";

  return (
    <>
      <div className="space-y-2 sm:col-span-2" data-original-picker>
        <Field label="Original invoice">
          <Select
            name="againstVoucherId"
            value={form.againstVoucherId}
            onChange={onPickOriginal}
            disabled={!form.partyLedgerId}
            placeholder={
              !form.partyLedgerId
                ? `Pick the ${credit ? "customer" : "supplier"} first`
                : candidates.length
                  ? "Not linked — I'll type its invoice no. and date"
                  : `No posted ${code === "SALES" ? "sales" : "purchases"} found — type its invoice no.`
            }
            options={candidates.map((v) => ({ value: v.id, label: label(v) }))}
          />
        </Field>
        {form.partyLedgerId && (
          <input
            type="search"
            name="originalSearch"
            aria-label={`Search the party's ${noun}s`}
            value={search}
            placeholder={`Search by ${noun} no.`}
            onChange={(e) => setSearch(e.target.value)}
            className={cn(FIELD, "max-w-[260px]")}
          />
        )}
      </div>

      {!form.againstVoucherId && (
        <>
          <Field label="Original invoice no.">
            <input
              type="text"
              name="originalInvoiceNo"
              value={form.originalInvoiceNo}
              maxLength={MAX_NO + 8}
              placeholder="As printed on the invoice"
              onChange={(e) => set({ originalInvoiceNo: e.target.value })}
              className={FIELD}
            />
          </Field>
          <Field label="Original invoice date">
            <input
              type="date"
              name="originalInvoiceDate"
              value={form.originalInvoiceDate}
              max={form.date || maxDate}
              onChange={(e) => set({ originalInvoiceDate: e.target.value })}
              className={FIELD}
            />
          </Field>
        </>
      )}

      {original && balance && (
        <div className="sm:col-span-2">
          <NoteBalanceView
            balance={balance}
            verb={credit ? "creditable" : "debitable"}
            against={original.number}
          />
          {!hasBalance(balance) && (
            <p role="alert" className="mt-1 text-[12.5px] text-warning-fg">
              Nothing is left on {original.number ?? "this invoice"} to{" "}
              {credit ? "credit" : "debit"}.
            </p>
          )}
        </div>
      )}

      <Field label="Reason" className={credit ? "sm:col-span-2" : undefined}>
        <Select
          name="noteReason"
          value={form.noteReason}
          onChange={(v) => onReason(v as EntryForm["noteReason"])}
          options={NOTE_REASONS}
          placeholder="Select…"
        />
      </Field>

      {!credit && (
        <>
          <Field label="Supplier's credit note no. (optional)">
            <input
              type="text"
              name="partyInvoiceNo"
              value={form.partyInvoiceNo}
              maxLength={MAX_NO + 8}
              placeholder="If the supplier sent one"
              onChange={(e) => set({ partyInvoiceNo: e.target.value })}
              className={FIELD}
            />
          </Field>
          <Field label="Credit note date (optional)">
            <input
              type="date"
              name="partyInvoiceDate"
              value={form.partyInvoiceDate}
              max={form.date || maxDate}
              onChange={(e) => set({ partyInvoiceDate: e.target.value })}
              className={FIELD}
            />
          </Field>
        </>
      )}
    </>
  );
}
