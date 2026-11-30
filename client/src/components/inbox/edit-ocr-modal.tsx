"use client";

/**
 * Edit OCR (plan 0008, FE3): correct what the reader misread, then save. The
 * saved reading is what a later bridge books. Tax comes from the server, both
 * on "Recompute" and again on save.
 */
import { X } from "lucide-react";
import { useEffect, useId, useState } from "react";

import * as api from "@/lib/api";
import type { DocumentDetail, Invoice } from "@/lib/api/types";
import {
  applyQtyRate,
  formFromInvoice,
  invoiceForRecompute,
  reviewedInvoice,
  validateForm,
  withServerTax,
  type EditForm,
  type EditLine,
  type FieldErrors,
} from "@/lib/ocr-edit";
import { cn } from "@/lib/utils";

const FIELD =
  "w-full rounded-lg border border-border bg-surface px-[9px] py-[7px] text-[13.5px] text-fg focus:border-brand focus:outline-none focus:ring-2 focus:ring-brand-tint";
const READ_ONLY = "bg-surface-muted text-muted";
const BTN =
  "inline-flex items-center justify-center rounded-lg border border-brand px-[15px] py-[7px] text-[13px] font-semibold shadow-[var(--shadow-card)] transition-colors disabled:pointer-events-none disabled:opacity-50";

const message = (err: unknown) =>
  err instanceof api.ApiError
    ? err.message
    : "Something went wrong. Please try again.";

export function EditOcrModal({
  detail,
  onClose,
  onSaved,
}: {
  detail: DocumentDetail;
  onClose: () => void;
  /** after a successful save, with the server's new view of the document */
  onSaved: (saved: DocumentDetail) => Promise<void> | void;
}) {
  const stored: Invoice[] = detail.extraction?.invoices ?? [];
  const [initial] = useState(() => stored.map(formFromInvoice));
  const [forms, setForms] = useState(initial);
  const [current, setCurrent] = useState(0);
  const [errors, setErrors] = useState<FieldErrors>({});
  const [problem, setProblem] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState<"save" | "recompute" | null>(null);
  const titleId = useId();

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [onClose]);

  const form = forms[current];
  const setForm = (next: EditForm) => {
    setForms((all) => all.map((f, i) => (i === current ? next : f)));
    setNotice(null);
  };
  const set = (key: keyof EditForm) => (value: string) =>
    setForm({ ...form, [key]: value } as EditForm);
  const setLine = (n: number, key: keyof EditLine) => (value: string) =>
    setForm({
      ...form,
      lines: form.lines.map((l, i) => (i === n ? { ...l, [key]: value } : l)),
    });

  async function recompute() {
    setBusy("recompute");
    setProblem(null);
    try {
      const next = applyQtyRate(form);
      const [result] = await api.recompute([
        invoiceForRecompute(stored[current], initial[current], next),
      ]);
      setForm(withServerTax(next, result));
      setNotice("Tax recomputed from the GST rates on the invoice. Review, then save.");
    } catch (err) {
      setProblem(message(err));
    } finally {
      setBusy(null);
    }
  }

  async function save() {
    const found = forms
      .map((f, i) => ({ i, e: validateForm(f, initial[i]) }))
      .find(({ e }) => Object.keys(e).length > 0);
    if (found) {
      setCurrent(found.i);
      setErrors(found.e);
      setProblem("Fix the highlighted fields, then save.");
      return;
    }
    setErrors({});
    setBusy("save");
    setProblem(null);
    try {
      const saved = await api.putExtraction(
        detail.id,
        forms.map((f, i) => reviewedInvoice(stored[i], initial[i], f))
      );
      await onSaved(saved);
    } catch (err) {
      setProblem(message(err));
    } finally {
      setBusy(null);
    }
  }

  const single = form.lines.length === 1;
  const field = (
    id: string,
    label: string,
    input: React.ReactNode,
    full = false
  ) => (
    <label
      key={id}
      className={cn(
        "flex flex-col gap-1 text-[12px] font-medium text-muted",
        full && "sm:col-span-2"
      )}
    >
      {label}
      {input}
      {errors[id] && (
        <span className="text-[12px] font-normal text-danger-fg">
          {errors[id]}
        </span>
      )}
    </label>
  );
  const textInput = (
    id: string,
    value: string,
    onChange: (v: string) => void,
    extra: React.InputHTMLAttributes<HTMLInputElement> = {}
  ) => (
    <input
      id={`ocr-${id}`}
      name={id}
      value={value}
      onChange={(e) => onChange(e.target.value)}
      aria-invalid={errors[id] ? true : undefined}
      {...extra}
      className={cn(
        FIELD,
        errors[id] && "border-danger-fg",
        extra.readOnly && READ_ONLY,
        extra.className
      )}
    />
  );
  const decimal = { inputMode: "decimal" as const, autoComplete: "off" };

  const lineFields = (line: EditLine, n: number) => {
    const suffix = single ? "" : ` (line ${n + 1})`;
    return [
      field(
        `hsn-${n}`,
        `HSN / SAC${suffix}`,
        textInput(
          `hsn-${n}`,
          line.hsn_sac,
          (v) => setLine(n, "hsn_sac")(v.replace(/[^0-9]/g, "")),
          { maxLength: 8, className: "font-mono" }
        )
      ),
      field(
        `item-${n}`,
        `Item${suffix}`,
        textInput(`item-${n}`, line.description, setLine(n, "description"))
      ),
      field(
        `quantity-${n}`,
        `Qty${suffix}`,
        textInput(`quantity-${n}`, line.quantity, setLine(n, "quantity"), decimal)
      ),
      field(
        `rate-${n}`,
        `Rate (₹)${suffix}`,
        textInput(`rate-${n}`, line.rate, setLine(n, "rate"), decimal)
      ),
      ...(single
        ? []
        : [
            field(
              `taxable-${n}`,
              `Taxable (₹)${suffix}`,
              textInput(
                `taxable-${n}`,
                line.taxable_value,
                setLine(n, "taxable_value"),
                decimal
              )
            ),
          ]),
    ];
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-start justify-center overflow-y-auto bg-[rgba(40,26,18,0.42)] px-4 py-[52px] backdrop-blur-[3px]"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        className="w-full max-w-[760px] rounded-[14px] border border-border bg-surface shadow-[0_24px_64px_rgba(40,26,18,0.28)]"
      >
        <div className="flex items-center justify-between gap-3 border-b border-border px-[18px] py-[14px]">
          <div className="min-w-0">
            <h3 id={titleId} className="font-display text-[16px] font-semibold">
              ✎ Edit document — fix OCR before posting
            </h3>
            <p className="truncate text-[12px] text-muted">{detail.filename}</p>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close"
            className="rounded-[7px] p-1.5 text-muted hover:bg-brand-tint hover:text-brand"
          >
            <X className="size-4" />
          </button>
        </div>

        <form
          className="px-[18px] py-4"
          noValidate
          onSubmit={(e) => {
            e.preventDefault();
            void save();
          }}
        >
          {forms.length > 1 && (
            <label className="mb-3 flex flex-col gap-1 text-[12px] font-medium text-muted">
              Invoice in this file
              <select
                value={current}
                onChange={(e) => {
                  setCurrent(Number(e.target.value));
                  setErrors({});
                  setNotice(null);
                }}
                className={FIELD}
              >
                {forms.map((f, i) => (
                  <option key={i} value={i}>
                    Invoice {i + 1} of {forms.length}
                    {f.invoice_number ? ` · ${f.invoice_number}` : ""}
                  </option>
                ))}
              </select>
            </label>
          )}

          <div className="grid grid-cols-1 gap-x-[14px] gap-y-[10px] sm:grid-cols-2">
            {field(
              "direction",
              "Type",
              <select
                id="ocr-direction"
                name="direction"
                value={form.direction}
                onChange={(e) =>
                  set("direction")(e.target.value as EditForm["direction"])
                }
                className={FIELD}
              >
                <option value="purchase">Purchase Invoice</option>
                <option value="sale">Sales Invoice</option>
                <option value="unknown">Not read — choose one</option>
              </select>
            )}
            {field(
              "invoice_number",
              "Invoice no",
              textInput("invoice_number", form.invoice_number, set("invoice_number"))
            )}
            {field(
              "party_name",
              "Party",
              textInput("party_name", form.party_name, set("party_name"))
            )}
            {field(
              "party_gstin",
              "GSTIN",
              textInput(
                "party_gstin",
                form.party_gstin,
                (v) => set("party_gstin")(v.toUpperCase().replace(/\s/g, "")),
                { maxLength: 15, className: "font-mono uppercase" }
              )
            )}
            {field(
              "invoice_date",
              "Date",
              textInput("invoice_date", form.invoice_date, set("invoice_date"), {
                type: "date",
              })
            )}
            {form.lines.flatMap(lineFields)}
            {field(
              "taxable",
              "Taxable (₹)",
              textInput("taxable", form.taxable, set("taxable"), {
                ...decimal,
                // several lines: the total is their sum, worked out on save
                readOnly: form.lines.length > 1,
              })
            )}
            {field(
              "cgst",
              "CGST (₹)",
              textInput("cgst", form.cgst, () => {}, { readOnly: true })
            )}
            {field(
              "sgst",
              "SGST (₹)",
              textInput("sgst", form.sgst, () => {}, { readOnly: true })
            )}
            {field(
              "igst",
              "IGST (₹)",
              textInput("igst", form.igst, () => {}, { readOnly: true })
            )}
            {field(
              "total",
              "Total (₹)",
              textInput("total", form.total, set("total"), decimal)
            )}
          </div>

          <div className="mt-3 rounded-[10px] border border-brand-subtle bg-brand-tint px-[15px] py-[11px] text-[13px]">
            <p className="mb-0.5 font-mono text-[10.5px] font-semibold uppercase tracking-[0.07em] text-brand">
              Tip
            </p>
            Correct whatever the OCR misread, then save. The maths and master
            matches are re-checked before you post — nothing is posted from
            here. CGST, SGST and IGST are worked out from the GST rates when
            you save.
          </div>

          {notice && (
            <p role="status" className="mt-3 text-[13px] text-success-fg">
              {notice}
            </p>
          )}
          {problem && (
            <p role="alert" className="mt-3 text-[13px] text-danger-fg">
              {problem}
            </p>
          )}

          <div className="mt-3 flex flex-wrap items-end gap-[13px]">
            <button
              type="submit"
              disabled={busy !== null}
              className={cn(BTN, "bg-brand text-brand-fg hover:bg-brand-hover")}
            >
              {busy === "save" ? "Saving…" : "Save corrections"}
            </button>
            <button
              type="button"
              onClick={() => void recompute()}
              disabled={busy !== null}
              className={cn(BTN, "bg-surface text-brand hover:bg-brand-tint")}
            >
              {busy === "recompute"
                ? "Recomputing…"
                : "↻ Recompute tax from qty × rate"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
