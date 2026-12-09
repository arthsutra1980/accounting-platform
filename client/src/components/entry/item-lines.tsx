"use client";

import { useState } from "react";
import { Plus, X } from "lucide-react";

import { NewStockItemDialog } from "@/components/masters/stock-dialogs";
import { GST_RATES, type StockItemRow } from "@/lib/api/types";
import {
  MAX_ITEM_LINES,
  newEntryItemRow,
  type EntryItemRow,
} from "@/lib/entry";
import { formatQty, plainCess } from "@/lib/stock";
import { useStockAccess, useStockItems } from "@/lib/stock-queries";
import { cn } from "@/lib/utils";

import { FIELD, Select } from "./fields";

const RATES = GST_RATES.map((r) => ({ value: r, label: `${r}%` }));

/** An item's GST rate as a picker value ("" when not one of C4's rates). */
const itemRate = (item: StockItemRow | undefined) =>
  item && (GST_RATES as readonly string[]).includes(item.gst_rate)
    ? item.gst_rate
    : "";

/**
 * "With items" rows for Sales/Purchase (S5): item, qty, rate, GST (defaulted
 * from the item). The server computes taxable values, tax and the lines.
 */
export function ItemLines({
  rows,
  onChange,
}: {
  rows: EntryItemRow[];
  onChange: (rows: EntryItemRow[]) => void;
}) {
  const stock = useStockItems();
  const access = useStockAccess();
  const [creatingFor, setCreatingFor] = useState<string | null>(null);
  // an item just created is selectable before S1 refetches
  const [created, setCreated] = useState<StockItemRow[]>([]);
  const loaded = stock.data?.items ?? [];
  const items = [...loaded, ...created.filter((c) => !loaded.some((i) => i.id === c.id))];
  const byId = new Map(items.map((i) => [i.id, i]));
  const options = items.map((i) => ({ value: i.id, label: `${i.name} (${i.unit})` }));

  const set = (key: string, patch: Partial<EntryItemRow>) =>
    onChange(rows.map((r) => (r.key === key ? { ...r, ...patch } : r)));
  const pick = (key: string, item: StockItemRow | undefined, id: string) =>
    set(key, { stockItemId: id, gstRate: itemRate(item) });

  return (
    <div className="space-y-2 sm:col-span-2">
      <div className="overflow-x-auto">
        <table className="w-full text-[13px]" aria-label="Items">
          <thead>
            <tr className="text-left text-[11.5px] uppercase tracking-wide text-muted-2">
              <th className="py-1 pr-2 font-semibold">Item</th>
              <th className="w-20 py-1 pr-2 text-right font-semibold">Qty</th>
              <th className="w-24 py-1 pr-2 text-right font-semibold">Rate (₹)</th>
              <th className="w-20 py-1 pr-2 font-semibold">GST</th>
              <th className="w-20 py-1 pr-2 text-right font-semibold">Cess %</th>
              <th className="w-7" />
            </tr>
          </thead>
          <tbody>
            {rows.map((r, i) => {
              const item = byId.get(r.stockItemId);
              return (
                <tr key={r.key} data-item-row={i} className="align-top">
                  <td className="py-1 pr-2">
                    <Select
                      name={`item-${i}`}
                      value={r.stockItemId}
                      onChange={(id) => pick(r.key, byId.get(id), id)}
                      options={options}
                      placeholder={options.length ? "Choose an item…" : "— no items yet —"}
                    />
                    <div className="mt-0.5 flex gap-2 text-[11.5px]">
                      {item && (
                        <span className="text-muted">
                          On hand {formatQty(item.close_qty)} {item.unit}
                        </span>
                      )}
                      {access.createItems && (
                        <button
                          type="button"
                          data-new-item={i}
                          onClick={() => setCreatingFor(r.key)}
                          className="font-medium text-brand hover:underline"
                        >
                          ＋ New item
                        </button>
                      )}
                    </div>
                  </td>
                  <td className="py-1 pr-2">
                    <input
                      name={`qty-${i}`}
                      aria-label="Quantity"
                      inputMode="decimal"
                      value={r.qty}
                      placeholder={item?.unit ?? "0"}
                      onChange={(e) => set(r.key, { qty: e.target.value })}
                      className={cn(FIELD, "text-right tabular")}
                    />
                  </td>
                  <td className="py-1 pr-2">
                    <input
                      name={`rate-${i}`}
                      aria-label="Rate"
                      inputMode="decimal"
                      value={r.rate}
                      placeholder="0.00"
                      onChange={(e) => set(r.key, { rate: e.target.value })}
                      className={cn(FIELD, "text-right tabular")}
                    />
                  </td>
                  <td className="py-1 pr-2">
                    <Select
                      name={`gst-${i}`}
                      value={r.gstRate}
                      onChange={(gstRate) => set(r.key, { gstRate })}
                      options={RATES}
                      placeholder="Item's"
                    />
                  </td>
                  <td className="py-1 pr-2">
                    <input
                      name={`cess-${i}`}
                      aria-label="Cess %"
                      inputMode="decimal"
                      value={r.cessRate}
                      // blank = the item's own cess (E-C3), shown as the hint
                      placeholder={plainCess(item?.cess_rate) || "—"}
                      onChange={(e) => set(r.key, { cessRate: e.target.value })}
                      className={cn(FIELD, "text-right tabular")}
                    />
                  </td>
                  <td className="py-1">
                    {rows.length > 1 && (
                      <button
                        type="button"
                        aria-label="Remove line"
                        onClick={() => onChange(rows.filter((x) => x.key !== r.key))}
                        className="mt-1 rounded-md p-1.5 text-muted hover:bg-danger-bg hover:text-danger-fg"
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
      {rows.length < MAX_ITEM_LINES && (
        <button
          type="button"
          onClick={() => onChange([...rows, newEntryItemRow()])}
          className="inline-flex items-center gap-1 rounded-md px-2 py-1 text-[12.5px] font-medium text-brand hover:bg-brand-subtle"
        >
          <Plus className="size-3.5" /> Add line
        </button>
      )}
      {creatingFor && (
        <NewStockItemDialog
          onClose={() => setCreatingFor(null)}
          onCreated={(item) => {
            setCreated((c) => [...c, item]);
            pick(creatingFor, item, item.id);
          }}
        />
      )}
    </div>
  );
}
