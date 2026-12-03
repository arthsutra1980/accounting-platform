"use client";

import { useState } from "react";
import { Link2, Trash2 } from "lucide-react";

import { Card, EmptyPanel, ErrorPanel, TableSkeleton } from "@/components/books/page-parts";
import { Panel } from "@/components/settings/parts";
import type { StockItemRow } from "@/lib/api/types";
import {
  changedBy,
  mappingScope,
  mappingTarget,
} from "@/lib/stock-inbox";
import {
  useForgetMapping,
  useStockAccess,
  useStockMappings,
} from "@/lib/stock-queries";
import { cn } from "@/lib/utils";

import { SELECT, TH, THEAD_ROW } from "./parts";

/**
 * Mappings (T5): which invoice descriptions resolve to which item (or to "not
 * stock"), for all parties or one. Read by everyone; "Forget" needs
 * masters:write (the server decides — a refusal is shown inline).
 */
export function StockMappings({ items }: { items: StockItemRow[] }) {
  const access = useStockAccess();
  const [itemId, setItemId] = useState("");
  const [notStock, setNotStock] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const mappings = useStockMappings({
    stockItemId: notStock ? null : itemId || null,
    notStock,
  });
  const forget = useForgetMapping();
  const [confirming, setConfirming] = useState<string | null>(null);
  const rows = mappings.data ?? [];
  const filtered = notStock || !!itemId;

  return (
    <Panel title="Mappings">
      <div className="space-y-3">
        <p className="text-[13px] text-muted">
          How invoice descriptions are matched to stock items. A mapping set
          when you resolve an inbox line applies to later invoices too.
        </p>
        <div className="flex flex-wrap items-center gap-3">
          <label className="flex items-center gap-1.5 text-[12.5px] text-muted">
            Item
            <select
              name="mapping_item"
              aria-label="Filter by item"
              value={notStock ? "" : itemId}
              disabled={notStock}
              onChange={(e) => setItemId(e.target.value)}
              className={SELECT}
            >
              <option value="">All items</option>
              {items.map((i) => (
                <option key={i.id} value={i.id}>
                  {i.name}
                </option>
              ))}
            </select>
          </label>
          <label className="flex items-center gap-1.5 text-[12.5px] text-fg">
            <input
              type="checkbox"
              name="mapping_not_stock"
              checked={notStock}
              onChange={(e) => setNotStock(e.target.checked)}
            />
            Not stock only
          </label>
        </div>
        {error && (
          <p role="alert" className="text-[12.5px] text-danger-fg">
            {error}
          </p>
        )}
        {mappings.isError ? (
          <Card>
            <ErrorPanel what="the mappings" onRetry={() => mappings.refetch()} />
          </Card>
        ) : mappings.isLoading || !mappings.data ? (
          <Card>
            <TableSkeleton rows={3} />
          </Card>
        ) : rows.length === 0 ? (
          <Card>
            <EmptyPanel icon={Link2} title={filtered ? "No mappings match" : "No mappings yet"}>
              {filtered
                ? "Try another item, or clear the filters."
                : "Choose or create an item for an invoice line in the Document inbox and it will show here."}
            </EmptyPanel>
          </Card>
        ) : (
          <Card>
            <div className="overflow-x-auto">
              <table className="w-full text-[13px]" aria-label="Stock mappings">
                <thead>
                  <tr className={THEAD_ROW}>
                    <th className={cn(TH, "px-3")}>Description</th>
                    <th className={cn(TH, "px-3")}>Scope</th>
                    <th className={cn(TH, "px-3")}>Maps to</th>
                    <th className={cn(TH, "px-3")}>Last changed</th>
                    <th className={cn(TH, "px-3")}>
                      <span className="sr-only">Actions</span>
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((m) => (
                    <tr
                      key={m.id}
                      data-mapping={m.id}
                      className="border-b border-line-soft last:border-0"
                    >
                      <td className="px-3 py-2.5 font-mono text-[12px]">
                        {m.description_key}
                      </td>
                      <td className="px-3 py-2.5">{mappingScope(m)}</td>
                      <td
                        className={cn(
                          "px-3 py-2.5",
                          m.stock_item_id ? "font-semibold" : "text-muted"
                        )}
                      >
                        {mappingTarget(m)}
                      </td>
                      <td className="px-3 py-2.5 text-muted">{changedBy(m)}</td>
                      <td className="whitespace-nowrap px-2 py-2 text-right">
                        {access.writeItems && confirming === m.id && (
                          <span
                            data-forget-confirm
                            className="inline-flex items-center gap-1.5 text-[12.5px]"
                          >
                            <span className="text-muted">
                              {m.party_id
                                ? "Forget for this party?"
                                : "Forget for all parties?"}
                            </span>
                            <button
                              type="button"
                              disabled={forget.isPending}
                              aria-label={`Confirm forget mapping ${m.description_key}`}
                              onClick={() => {
                                setError(null);
                                forget.mutate(m.id, {
                                  onSuccess: (o) => {
                                    setConfirming(null);
                                    if (o.kind === "refused") setError(o.message);
                                  },
                                });
                              }}
                              className="rounded-md px-2 py-1 font-medium text-danger-fg hover:bg-surface-muted disabled:opacity-50"
                            >
                              Forget
                            </button>
                            <button
                              type="button"
                              disabled={forget.isPending}
                              onClick={() => setConfirming(null)}
                              className="rounded-md px-2 py-1 font-medium text-muted hover:bg-surface-muted"
                            >
                              Cancel
                            </button>
                          </span>
                        )}
                        {access.writeItems && confirming !== m.id && (
                          <button
                            type="button"
                            disabled={forget.isPending}
                            aria-label={`Forget mapping ${m.description_key}`}
                            onClick={() => {
                              setError(null);
                              setConfirming(m.id);
                            }}
                            className="inline-flex items-center gap-1 rounded-md px-2 py-1 text-[12.5px] font-medium text-muted hover:bg-surface-muted hover:text-danger-fg disabled:opacity-50"
                          >
                            <Trash2 className="size-3.5" /> Forget
                          </button>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Card>
        )}
      </div>
    </Panel>
  );
}
