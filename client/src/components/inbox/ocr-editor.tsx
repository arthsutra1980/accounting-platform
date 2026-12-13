"use client";

/**
 * Edit OCR, in the detail panel (plan 0008, FE3 → FE3b): correct what the
 * reader misread, then save. The saved reading is what a later bridge books.
 * Tax always comes from the server: live while qty / rate / GST % / taxable
 * change (debounced `POST /recompute`), and again on save.
 *
 * On a `rejected_duplicate` document the same editor is "Fix & re-check": the
 * save re-runs the duplicate check (BE4.3). Any save can come back as a
 * duplicate (409) or, on a rejected doc, as "identity required" (422).
 */
import { ArrowLeft, Lock } from "lucide-react";
import { useEffect, useId, useMemo, useRef, useState } from "react";

import * as api from "@/lib/api";
import type { DocumentDetail, Invoice } from "@/lib/api/types";
import {
  addLine,
  applyQtyRate,
  canPreviewTax,
  formFromInvoice,
  invoiceForRecompute,
  isDirty,
  isFixAndRecheck,
  removeLine,
  reviewedInvoice,
  saveFailure,
  validateForm,
  withServerTax,
  type EditForm,
  type EditLine,
  type FieldErrors,
} from "@/lib/ocr-edit";
import type { EditField } from "@/lib/review-issues";
import { STATE_CODES, STATE_SELECT_OPTIONS } from "@/lib/states";
import { confirmDiscard } from "@/lib/unsaved-changes";
import { cn } from "@/lib/utils";

/**
 * Matches `app/domain/classify.py` (`_determine_nature` + `_compute_taxes`),
 * which `recompute` runs on every save: tax per line = taxable × GST rate;
 * inter-state (supplier state ≠ recipient state, the party's state read from
 * its GSTIN, else place of supply vs the company's state) → IGST, otherwise
 * split equally into CGST and SGST.
 */
export const TAX_LOCK_HINT =
  "Auto-calculated from taxable value × GST rate, line by line. IGST when the party's state (from its GSTIN) differs from your company's state; otherwise split equally into CGST + SGST.";

const PANEL =
  "rounded-[var(--radius)] border border-border bg-surface p-[18px] shadow-[var(--shadow-card)]";
const FIELD =
  "w-full rounded-lg border border-border bg-surface px-[9px] py-[7px] text-[13.5px] text-fg focus:border-brand focus:outline-none focus:ring-2 focus:ring-brand-tint";
const READ_ONLY = "bg-surface-muted text-muted";
const BTN =
  "inline-flex items-center justify-center rounded-lg border border-brand px-[15px] py-[7px] text-[13px] font-semibold shadow-[var(--shadow-card)] transition-colors disabled:pointer-events-none disabled:opacity-50";

/** how long typing must pause before tax is previewed */
export const PREVIEW_DELAY_MS = 400;

type Recalc = "qty-rate" | "tax";

/**
 * A debounce that knows what's stale: `bump()` on every edit cancels the
 * pending task, and a task's `isLatest()` turns false once anything newer
 * happened (so a slow `/recompute` answer never overwrites newer typing).
 */
function useLatestOnly(delay: number) {
  const version = useRef(0);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  useEffect(
    () => () => {
      version.current += 1;
      if (timer.current) clearTimeout(timer.current);
    },
    []
  );
  return useMemo(
    () => ({
      bump() {
        version.current += 1;
        if (timer.current) clearTimeout(timer.current);
        timer.current = null;
      },
      later(task: (isLatest: () => boolean) => void) {
        const asked = version.current;
        timer.current = setTimeout(() => {
          timer.current = null;
          task(() => asked === version.current);
        }, delay);
      },
    }),
    [delay]
  );
}

export function OcrEditor({
  detail,
  onBack,
  onSaved,
  onDirtyChange,
  onOpenDocument,
  focusField,
  focusInvoice = 0,
}: {
  /** a snapshot: polls landing mid-edit must not change it */
  detail: DocumentDetail;
  onBack: () => void;
  /** after a successful save, with the server's new view of the document */
  onSaved: (saved: DocumentDetail) => Promise<void> | void;
  /** keep it stable (e.g. a state setter): it is an effect dependency */
  onDirtyChange?: (dirty: boolean) => void;
  /** show another document (the original of a duplicate) */
  onOpenDocument?: (id: string) => void;
  /** open scrolled to, and focused on, this input */
  focusField?: EditField;
  /** which invoice of the file to open on */
  focusInvoice?: number;
}) {
  const stored: Invoice[] = detail.extraction?.invoices ?? [];
  const recheck = isFixAndRecheck(detail);
  const [initial] = useState(() => stored.map(formFromInvoice));
  const [forms, setForms] = useState(initial);
  const [current, setCurrent] = useState(focusInvoice);
  const formRef = useRef<HTMLFormElement>(null);
  useEffect(() => {
    if (!focusField) return;
    const el = formRef.current?.querySelector<HTMLElement>(
      `[name="${focusField}"]`
    );
    el?.scrollIntoView?.({ block: "center" });
    el?.focus();
  }, [focusField]);
  /** the input of a just-added line, to focus once it is there */
  const focusNext = useRef<string | null>(null);
  const [errors, setErrors] = useState<FieldErrors>({});
  const [problem, setProblem] = useState<string | null>(null);
  const [duplicateOf, setDuplicateOf] = useState<{
    id: string;
    filename: string;
  } | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState<"save" | "recompute" | null>(null);
  const [previewing, setPreviewing] = useState(false);
  const titleId = useId();
  const taxHintId = useId();
  const latest = useLatestOnly(PREVIEW_DELAY_MS);

  const dirty = isDirty(forms, initial);
  useEffect(() => {
    onDirtyChange?.(dirty);
  }, [dirty, onDirtyChange]);
  useEffect(
    () => () => {
      onDirtyChange?.(false);
    },
    [onDirtyChange]
  );

  const form = forms[current];
  useEffect(() => {
    if (!focusNext.current) return;
    formRef.current
      ?.querySelector<HTMLElement>(`[name="${focusNext.current}"]`)
      ?.focus();
    focusNext.current = null;
  }, [form.lines.length]);
  const putForm = (index: number, next: EditForm) =>
    setForms((all) => all.map((f, i) => (i === index ? next : f)));

  async function preview(
    index: number,
    next: EditForm,
    isLatest: () => boolean
  ) {
    if (!canPreviewTax(next)) return;
    setPreviewing(true);
    try {
      const [result] = await api.recompute([
        invoiceForRecompute(stored[index], initial[index], next),
      ]);
      // typed since? that edit's own preview will follow
      if (isLatest()) putForm(index, withServerTax(next, result));
    } catch {
      // only a preview: Save works the tax out again and reports errors
    } finally {
      if (isLatest()) setPreviewing(false);
    }
  }

  function edit(next: EditForm, recalc?: Recalc) {
    latest.bump();
    setPreviewing(false);
    const shown = recalc === "qty-rate" ? applyQtyRate(next) : next;
    putForm(current, shown);
    setNotice(null);
    if (!recalc) return;
    const index = current;
    latest.later((isLatest) => void preview(index, shown, isLatest));
  }
  // (key, value) setters, called only from event handlers
  const set = (key: keyof EditForm, value: string, recalc?: Recalc) =>
    edit({ ...form, [key]: value } as EditForm, recalc);
  /** errors are keyed by line number, which adding or removing shifts */
  function changeLines(next: EditForm) {
    setErrors({});
    setProblem(null);
    edit(next, "tax");
  }
  const setLine = (
    n: number,
    key: Exclude<keyof EditLine, "src">,
    value: string,
    recalc?: Recalc
  ) =>
    edit(
      {
        ...form,
        lines: form.lines.map((l, i) => (i === n ? { ...l, [key]: value } : l)),
      },
      recalc
    );

  async function recompute() {
    latest.bump();
    setBusy("recompute");
    setProblem(null);
    try {
      const next = applyQtyRate(form);
      const [result] = await api.recompute([
        invoiceForRecompute(stored[current], initial[current], next),
      ]);
      putForm(current, withServerTax(next, result));
      setNotice("Tax recomputed from the GST rates on the invoice. Review, then save.");
    } catch (err) {
      setProblem(
        err instanceof api.ApiError
          ? err.message
          : "Something went wrong. Please try again."
      );
    } finally {
      setBusy(null);
      setPreviewing(false);
    }
  }

  async function save() {
    const found = forms
      .map((f, i) => ({ i, e: validateForm(f, initial[i]) }))
      .find(({ e }) => Object.keys(e).length > 0);
    setDuplicateOf(null);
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
      const failure = saveFailure(err);
      if (failure.kind === "duplicate") {
        setDuplicateOf(failure.original);
      } else if (failure.kind === "identity_required") {
        // identity only exists for one-invoice documents
        setCurrent(0);
        // flag only the blank field(s); if neither is blank the server
        // still couldn't use them, so flag both
        const gstinBlank = !forms[0].party_gstin.trim();
        const numberBlank = !forms[0].invoice_number.trim();
        const both = gstinBlank === numberBlank;
        setErrors({
          ...(both || gstinBlank
            ? { party_gstin: "Enter the supplier GSTIN" }
            : {}),
          ...(both || numberBlank
            ? { invoice_number: "Enter the invoice number" }
            : {}),
        });
        setProblem(failure.message);
      } else {
        setProblem(failure.message);
      }
    } finally {
      setBusy(null);
    }
  }

  function back() {
    if (dirty && !confirmDiscard()) return;
    onBack();
  }

  const single = form.lines.length === 1;
  const field = (
    id: string,
    label: React.ReactNode,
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
  const stateSelect = (
    id: "place_of_supply_code" | "party_state_code",
    label: string,
    recalc?: Recalc
  ) =>
    field(
      id,
      label,
      <select
        id={`ocr-${id}`}
        name={id}
        value={form[id]}
        onChange={(e) => set(id, e.target.value, recalc)}
        className={FIELD}
      >
        <option value="">Not set</option>
        {/* a misread code still has to show as itself */}
        {form[id] && !(form[id] in STATE_CODES) && (
          <option value={form[id]}>{form[id]} · unknown code</option>
        )}
        {STATE_SELECT_OPTIONS.map((o) => (
          <option key={o.value} value={o.value}>
            {o.label}
          </option>
        ))}
      </select>
    );
  const decimal = { inputMode: "decimal" as const, autoComplete: "off" };
  /** CGST / SGST / IGST: shown, never typed */
  const lockedTax = (id: "cgst" | "sgst" | "igst", label: string) =>
    field(
      id,
      <span className="inline-flex items-center gap-1" title={TAX_LOCK_HINT}>
        {label}
        <Lock aria-hidden="true" className="size-3" data-lock />
      </span>,
      textInput(id, form[id], () => {}, {
        readOnly: true,
        "aria-readonly": true,
        title: TAX_LOCK_HINT,
        "aria-describedby": taxHintId,
        className: "cursor-not-allowed border-dashed",
      })
    );

  const lineFields = (line: EditLine, n: number) => {
    const suffix = single ? "" : ` (line ${n + 1})`;
    return [
      field(
        `hsn-${n}`,
        `HSN / SAC${suffix}`,
        textInput(
          `hsn-${n}`,
          line.hsn_sac,
          (v) => setLine(n, "hsn_sac", v.replace(/[^0-9]/g, "")),
          { maxLength: 8, className: "font-mono" }
        )
      ),
      field(
        `item-${n}`,
        `Item${suffix}`,
        textInput(`item-${n}`, line.description, (v) => setLine(n, "description", v))
      ),
      field(
        `quantity-${n}`,
        `Qty${suffix}`,
        textInput(
          `quantity-${n}`,
          line.quantity,
          (v) => setLine(n, "quantity", v, "qty-rate"),
          decimal
        )
      ),
      field(
        `rate-${n}`,
        `Rate (₹)${suffix}`,
        textInput(`rate-${n}`, line.rate, (v) => setLine(n, "rate", v, "qty-rate"), decimal)
      ),
      field(
        `gst-${n}`,
        `GST %${suffix}`,
        textInput(`gst-${n}`, line.gst_rate, (v) => setLine(n, "gst_rate", v, "tax"), decimal)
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
                (v) => setLine(n, "taxable_value", v, "tax"),
                decimal
              )
            ),
          ]),
    ];
  };

  return (
    <div className={PANEL} aria-labelledby={titleId} role="region">
      <button
        type="button"
        onClick={back}
        className="mb-3 inline-flex items-center gap-1 text-[12.5px] font-semibold text-brand hover:underline"
      >
        <ArrowLeft className="size-3.5" aria-hidden="true" /> Back to document
      </button>
      <div className="mb-3 min-w-0">
        <h3 id={titleId} className="font-display text-[15px] font-semibold">
          {recheck
            ? "✎ Fix & re-check rejected document"
            : "✎ Edit document — fix OCR before posting"}
        </h3>
        <p className="truncate text-[12px] text-muted">{detail.filename}</p>
      </div>

      <form
        ref={formRef}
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
                set("direction", e.target.value, "tax")
              }
              className={FIELD}
            >
              <option value="purchase">Purchase Invoice</option>
              <option value="sale">Sales Invoice</option>
              <option value="unknown">Not set — choose Sale or Purchase</option>
            </select>
          )}
          {field(
            "invoice_number",
            "Invoice no",
            textInput("invoice_number", form.invoice_number, (v) => set("invoice_number", v))
          )}
          {field(
            "party_name",
            "Party",
            textInput("party_name", form.party_name, (v) => set("party_name", v))
          )}
          {field(
            "party_gstin",
            "GSTIN",
            textInput(
              "party_gstin",
              form.party_gstin,
              // the GSTIN's state decides IGST vs CGST + SGST
              (v) =>
                set("party_gstin", v.toUpperCase().replace(/\s/g, ""), "tax"),
              { maxLength: 15, className: "font-mono uppercase" }
            )
          )}
          {stateSelect("party_state_code", "Party state", "tax")}
          {field(
            "party_pincode",
            "Party pincode",
            textInput(
              "party_pincode",
              form.party_pincode,
              (v) => set("party_pincode", v.replace(/\s/g, "")),
              { maxLength: 6, inputMode: "numeric", className: "font-mono" }
            )
          )}
          {stateSelect("place_of_supply_code", "Place of supply", "tax")}
          {field(
            "invoice_date",
            "Date",
            textInput("invoice_date", form.invoice_date, (v) => set("invoice_date", v), {
              type: "date",
            })
          )}
          {form.lines.flatMap((line, n) => [
            ...lineFields(line, n),
            ...(single
              ? []
              : [
                  <div key={`remove-${n}`} className="flex items-end justify-end">
                    <button
                      type="button"
                      onClick={() => changeLines(removeLine(form, n))}
                      className="py-[7px] text-[12.5px] font-semibold text-muted hover:text-danger-fg hover:underline"
                    >
                      Remove line {n + 1}
                    </button>
                  </div>,
                ]),
          ])}
          <div className="sm:col-span-2">
            <button
              type="button"
              onClick={() => {
                focusNext.current = `hsn-${form.lines.length}`;
                changeLines(addLine(form));
              }}
              className="text-[12.5px] font-semibold text-brand hover:underline"
            >
              + Add line
            </button>
          </div>
          {field(
            "taxable",
            "Taxable (₹)",
            textInput("taxable", form.taxable, (v) => set("taxable", v, "tax"), {
              ...decimal,
              // several lines: the total is their sum, worked out on save
              readOnly: form.lines.length > 1,
            })
          )}
          {lockedTax("cgst", "CGST (₹)")}
          {lockedTax("sgst", "SGST (₹)")}
          {lockedTax("igst", "IGST (₹)")}
          {field(
            "total",
            "Total (₹)",
            textInput(
              "total",
              form.total,
              // typed: from now on the total the round-off is derived from
              (v) => edit({ ...form, total: v, printed_total: v }),
              decimal
            )
          )}
        </div>
        <p id={taxHintId} className="mt-2 flex items-start gap-1 text-[12px] text-muted">
          <Lock aria-hidden="true" className="mt-[2px] size-3 shrink-0" />
          <span>CGST, SGST and IGST: {TAX_LOCK_HINT}</span>
        </p>

        <div className="mt-3 rounded-[10px] border border-brand-subtle bg-brand-tint px-[15px] py-[11px] text-[13px]">
          <p className="mb-0.5 font-mono text-[10.5px] font-semibold uppercase tracking-[0.07em] text-brand">
            Tip
          </p>
          {recheck
            ? "Correct the invoice number or GSTIN the OCR misread, then save. The document is checked for duplicates again: if it's clean it moves to Review."
            : "Correct whatever the OCR misread, then save. The maths and master matches are re-checked before you post — nothing is posted from here."}
        </div>

        <p role="status" aria-live="polite" className="mt-3 text-[13px] empty:hidden">
          {previewing ? (
            <span className="text-muted">Updating tax…</span>
          ) : notice ? (
            <span className="text-success-fg">{notice}</span>
          ) : null}
        </p>
        {duplicateOf && (
          <div
            role="alert"
            className="mt-3 rounded-[10px] border border-danger-fg/30 bg-danger-bg px-[15px] py-[11px] text-[13px] text-danger-fg"
          >
            {recheck ? "Still a duplicate of " : "Duplicate of "}
            <b className="break-all">{duplicateOf.filename}</b>
            {recheck
              ? "."
              : " — the same GSTIN and invoice number are already there. Nothing was saved."}{" "}
            {onOpenDocument && (
              <button
                type="button"
                onClick={() => onOpenDocument(duplicateOf.id)}
                className="font-semibold underline"
              >
                Open the original
              </button>
            )}
          </div>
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
            {busy === "save"
              ? "Saving…"
              : recheck
                ? "Save & re-check"
                : "Save corrections"}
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
  );
}
