"use client";

/**
 * The stock chip on an inbox reading line, and the actions that resolve it
 * (plan 0012b, ADR-0031). P4: the status, `via`, flags and messages are the
 * server's; this only renders them, filters the picker by search, and gates
 * the buttons by `can_add_mapping` / `can_change_mapping`. All reading text is
 * rendered as plain text (React escapes it).
 */
import { useState } from "react";

import { Field, FIELD, Select } from "@/components/entry/fields";
import { Dialog } from "@/components/settings/parts";
import { GST_RATES } from "@/lib/api/types";
import type { DocumentInvoice, LineStock } from "@/lib/api/types";
import {
  filterStock,
  formatGstRate,
  UQC_UNITS,
} from "@/lib/stock";
import {
  attentionText,
  chipView,
  itemFromLineInput,
  LIVE_DRAFT_NOTE,
  lineActions,
  lineItemForm,
  lineItemProblem,
  lineStock,
  mappingInput,
  type ChipTone,
  type LineItemForm,
} from "@/lib/stock-inbox";
import {
  useCreateItemFromLine,
  useForgetMapping,
  usePutMapping,
  useStockItems,
} from "@/lib/stock-queries";
import { cn } from "@/lib/utils";

type Line = DocumentInvoice["items"][number];

const TONE: Record<ChipTone, string> = {
  good: "bg-success-bg text-success-fg",
  warn: "bg-warning-bg text-warning-fg",
  bad: "bg-danger-bg text-danger-fg",
  neutral: "bg-surface-muted text-muted",
};

const BTN =
  "rounded-md border border-border bg-surface px-2 py-0.5 text-[12px] font-medium text-brand hover:bg-brand-tint disabled:pointer-events-none disabled:opacity-50";

/** The chip alone: label, "via …", the matched item and the server's message. */
export function StockChip({ stock }: { stock: LineStock }) {
  const v = chipView(stock);
  return (
    <span className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-0.5">
      <span
        data-stock-status={stock.status}
        className={cn(
          "rounded-full px-2.5 py-0.5 text-xs font-medium",
          TONE[v.tone]
        )}
      >
        {v.label}
        {v.via && <span className="font-normal"> · via {v.via}</span>}
      </span>
      {stock.stock_item_name && (
        <span className="break-words text-[12.5px]">
          → {stock.stock_item_name}
          {stock.stock_item_unit && (
            <span className="text-muted"> ({stock.stock_item_unit})</span>
          )}
        </span>
      )}
      {stock.message && (
        <span
          data-stock-message
          className="basis-full break-words text-[12px] text-muted"
        >
          {stock.message}
        </span>
      )}
      {(stock.status === "needs_unit" || stock.status === "needs_qty") && (
        <span
          data-stock-fix-hint
          className="basis-full break-words text-[12px] text-muted"
        >
          Fix the {stock.status === "needs_unit" ? "unit" : "quantity"} with{" "}
          <b className="text-fg">✎ Edit OCR</b>.
        </span>
      )}
    </span>
  );
}

/** Per invoice: "N lines need attention" and the live-draft note (server data). */
export function InvoiceStockNotes({ invoice }: { invoice: DocumentInvoice }) {
  const attention = attentionText(invoice);
  const draft = invoice.has_live_draft === true;
  const hasStock = invoice.items.some((l) => lineStock(l));
  if (!hasStock || (!attention && !draft)) return null;
  return (
    <div className="mb-2 space-y-1 text-[12.5px]" data-stock-notes>
      {attention && (
        <p
          data-stock-attention
          className="rounded-lg bg-warning-bg px-3 py-1.5 font-medium text-warning-fg"
        >
          {attention}
        </p>
      )}
      {draft && (
        <p data-stock-draft-note className="text-muted">
          {LIVE_DRAFT_NOTE}
        </p>
      )}
    </div>
  );
}

/** "Stock" row content for one reading line; nothing when stock is off. */
export function LineStockCell({
  documentId,
  invoice,
  line,
  lineIndex,
}: {
  documentId: string;
  invoice: DocumentInvoice;
  line: Line;
  lineIndex: number;
}) {
  const stock = lineStock(line);
  if (!stock) return null;
  const acts = lineActions(stock);
  if (!(acts.choose || acts.create || acts.notStock || acts.forget))
    return <StockChip stock={stock} />;
  return (
    <div className="space-y-1.5">
      <StockChip stock={stock} />
      <LineStockActions
        documentId={documentId}
        invoice={invoice}
        line={line}
        lineIndex={lineIndex}
        stock={stock}
      />
    </div>
  );
}

function LineStockActions({
  documentId,
  invoice,
  line,
  lineIndex,
  stock,
}: {
  documentId: string;
  invoice: DocumentInvoice;
  line: Line;
  lineIndex: number;
  stock: LineStock;
}) {
  const acts = lineActions(stock);
  const put = usePutMapping();
  const forget = useForgetMapping();
  const create = useCreateItemFromLine();
  const [mode, setMode] = useState<null | "choose" | "create" | "forget">(
    null
  );
  const [scoped, setScoped] = useState(
    !!invoice.party_id && stock.mapping_party_id !== null
  );
  const [error, setError] = useState<string | null>(null);
  const canScope = !!invoice.party_id;
  const busy = put.isPending || forget.isPending || create.isPending;

  const settle = (o: { kind: string; message?: string }) => {
    if (o.kind === "refused") setError(o.message ?? "Couldn't save that.");
    else {
      setError(null);
      setMode(null);
    }
  };
  const save = (stockItemId: string | null) =>
    put.mutate(
      mappingInput({
        description: line.description,
        stockItemId,
        scoped,
        partyId: invoice.party_id,
        documentId,
      }),
      { onSuccess: settle }
    );

  return (
    <div className="space-y-1.5" data-stock-actions>
      <div className="flex flex-wrap items-center gap-1.5">
        {acts.choose && (
          <button
            type="button"
            className={BTN}
            disabled={busy}
            onClick={() => setMode(mode === "choose" ? null : "choose")}
          >
            {acts.changing ? "Change" : "Choose item…"}
          </button>
        )}
        {acts.create && (
          <button
            type="button"
            className={BTN}
            disabled={busy}
            onClick={() => setMode("create")}
          >
            Create item
          </button>
        )}
        {acts.notStock && (
          <button
            type="button"
            className={BTN}
            disabled={busy}
            onClick={() => save(null)}
          >
            Not a stock item
          </button>
        )}
        {acts.forget && (
          <button
            type="button"
            className={cn(BTN, "text-danger-fg")}
            disabled={busy}
            onClick={() => setMode(mode === "forget" ? null : "forget")}
          >
            Forget mapping
          </button>
        )}
        {mode === "forget" && (
          <span
            data-forget-confirm
            className="inline-flex items-center gap-1.5 text-[12.5px]"
          >
            <span className="text-muted">
              {stock.mapping_party_id
                ? "Forget this mapping for this party?"
                : "Forget this mapping for all parties?"}
            </span>
            <button
              type="button"
              className={cn(BTN, "text-danger-fg")}
              disabled={busy}
              onClick={() =>
                forget.mutate(stock.mapping_id!, { onSuccess: settle })
              }
            >
              Yes, forget
            </button>
            <button
              type="button"
              className={BTN}
              disabled={busy}
              onClick={() => setMode(null)}
            >
              Cancel
            </button>
          </span>
        )}
        {(acts.choose || acts.create || acts.notStock) && (
          <label
            className={cn(
              "inline-flex items-center gap-1 text-[12px]",
              canScope ? "text-fg" : "text-muted-2"
            )}
            title={
              canScope
                ? undefined
                : "This invoice's party doesn't exist yet, so a mapping can only be for all parties"
            }
          >
            <input
              type="checkbox"
              name="only_for_party"
              checked={scoped && canScope}
              disabled={!canScope || busy}
              onChange={(e) => setScoped(e.target.checked)}
            />
            Only for {invoice.party_name || "this party"}
          </label>
        )}
      </div>
      {mode === "choose" && (
        <ItemPicker
          disabled={busy}
          onPick={(id) => save(id)}
          onCancel={() => setMode(null)}
        />
      )}
      {error && (
        <p role="alert" className="text-[12.5px] text-danger-fg">
          {error}
        </p>
      )}
      {mode === "create" && (
        <CreateItemDialog
          line={line}
          partyName={scoped && canScope ? invoice.party_name : null}
          busy={create.isPending}
          onClose={() => setMode(null)}
          onConfirm={(form, fail) =>
            create.mutate(
              {
                documentId,
                invoiceIndex: invoice.invoice_index,
                lineIndex,
                body: itemFromLineInput(stock, form, scoped && canScope),
              },
              {
                onSuccess: (o) =>
                  o.kind === "refused" ? fail(o.message) : settle(o),
              }
            )
          }
        />
      )}
    </div>
  );
}

/** Searchable picker over the company's items (S1): name, unit, HSN. */
function ItemPicker({
  onPick,
  onCancel,
  disabled,
}: {
  onPick: (id: string) => void;
  onCancel: () => void;
  disabled?: boolean;
}) {
  const items = useStockItems({}, true);
  const [query, setQuery] = useState("");
  const rows = items.data ? filterStock(items.data.items, query) : [];
  return (
    <div
      className="space-y-1.5 rounded-lg border border-border bg-surface-2 p-2"
      data-item-picker
    >
      <div className="flex items-center gap-2">
        <input
          name="item_search"
          type="search"
          autoFocus
          value={query}
          placeholder="Search items or HSN/SAC"
          aria-label="Search stock items"
          onChange={(e) => setQuery(e.target.value)}
          className={cn(FIELD, "h-8 flex-1 text-[12.5px]")}
        />
        <button type="button" className={BTN} onClick={onCancel}>
          Cancel
        </button>
      </div>
      {items.isError ? (
        <p role="alert" className="text-[12.5px] text-danger-fg">
          Couldn&apos;t load the stock items.
        </p>
      ) : !items.data ? (
        <p role="status" className="text-[12.5px] text-muted">
          Loading items…
        </p>
      ) : rows.length === 0 ? (
        <p className="text-[12.5px] text-muted">
          {query.trim() ? `No items match “${query.trim()}”.` : "No stock items yet."}
        </p>
      ) : (
        <ul className="max-h-48 space-y-0.5 overflow-y-auto">
          {rows.map((i) => (
            <li key={i.id}>
              <button
                type="button"
                data-pick={i.id}
                disabled={disabled}
                onClick={() => onPick(i.id)}
                className="flex w-full items-baseline gap-2 rounded px-2 py-1 text-left text-[12.5px] hover:bg-brand-tint disabled:opacity-50"
              >
                <span className="font-medium">{i.name}</span>
                <span className="text-muted">{i.unit}</span>
                <span className="font-mono text-[11.5px] text-muted-2">
                  {i.hsn_sac ? `HSN ${i.hsn_sac}` : "no HSN"}
                </span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

const GST_OPTIONS = GST_RATES.map((r) => ({ value: r, label: formatGstRate(r) }));
const UNIT_OPTIONS = UQC_UNITS.map((u) => ({ value: u, label: u }));

/** T6 dialog, prefilled from the line; the server validates and decides. */
function CreateItemDialog({
  line,
  partyName,
  busy,
  onClose,
  onConfirm,
}: {
  line: Line;
  /** set when the mapping will be for this party only */
  partyName: string | null;
  busy: boolean;
  onClose: () => void;
  onConfirm: (form: LineItemForm, fail: (message: string) => void) => void;
}) {
  const [form, setForm] = useState(() => lineItemForm(line));
  const [error, setError] = useState<string | null>(null);
  const set = (p: Partial<LineItemForm>) => setForm((f) => ({ ...f, ...p }));
  return (
    <Dialog
      title="Create stock item from this line"
      confirmLabel="Create item"
      busy={busy}
      error={error}
      onClose={onClose}
      onConfirm={() => {
        const problem = lineItemProblem(form);
        if (problem) return setError(problem);
        setError(null);
        onConfirm(form, setError);
      }}
    >
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="Item name" className="sm:col-span-2">
          <input
            name="name"
            autoFocus
            value={form.name}
            maxLength={120}
            onChange={(e) => set({ name: e.target.value })}
            className={FIELD}
          />
        </Field>
        <Field label="Unit">
          <Select
            name="unit"
            value={form.unit}
            onChange={(unit) => set({ unit })}
            options={UNIT_OPTIONS}
          />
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
        <Field label="HSN / SAC (optional)">
          <input
            name="hsn_sac"
            value={form.hsn_sac}
            inputMode="numeric"
            maxLength={8}
            onChange={(e) => set({ hsn_sac: e.target.value.replace(/\D/g, "") })}
            className={cn(FIELD, "font-mono")}
          />
        </Field>
      </div>
      <p className="text-[12.5px] text-muted">
        This line&apos;s description will map to the new item{" "}
        {partyName ? `for ${partyName} only` : "for all parties"}.
      </p>
    </Dialog>
  );
}
