"use client";

import Link from "next/link";
import { useState } from "react";
import {
  History,
  Package,
  Pencil,
  Plus,
  Trash2,
  TriangleAlert,
} from "lucide-react";

import {
  BooksHeader,
  Card,
  EmptyPanel,
  ErrorPanel,
  NoCompany,
  TableSkeleton,
} from "@/components/books/page-parts";
import { Notice, Panel } from "@/components/settings/parts";
import { Button } from "@/components/ui/button";
import { ApiError } from "@/lib/api/errors";
import type { StockItemRow, StockList, StockStatus } from "@/lib/api/types";
import { useAuth } from "@/lib/auth/auth-context";
import { useFinancialYears } from "@/lib/books-queries";
import { isNoYear } from "@/lib/masters";
import {
  filterStock,
  formatGstRate,
  formatQty,
  formatRate,
  formatValue,
  movementsHref,
  negativeBanner,
  statusLabel,
} from "@/lib/stock";
import { stockGroupOptions, stockGroupTree } from "@/lib/stock-groups";
import {
  useStockAccess,
  useStockEnabled,
  useStockGroups,
  useStockItems,
} from "@/lib/stock-queries";
import { cn } from "@/lib/utils";

import {
  FySelect,
  NoYear,
  PILL,
  SearchBox,
  SELECT,
  TH,
  THEAD_ROW,
} from "./parts";
import { StockMappings } from "./stock-mappings";
import { StockOff } from "./stock-off";
import {
  DeleteStockItemDialog,
  EditStockItemDialog,
  NewStockItemDialog,
  OpeningStockDialog,
} from "./stock-dialogs";

const STATUS_TONE: Record<StockStatus, string> = {
  ok: "bg-success-bg text-success-fg",
  low: "bg-warning-bg text-warning-fg",
  negative: "bg-danger-bg text-danger-fg",
};

export function StockStatusPill({ item }: { item: StockItemRow }) {
  return (
    <span
      className={cn(
        PILL,
        STATUS_TONE[item.status as StockStatus] ??
          "bg-surface-muted text-muted",
      )}
    >
      {statusLabel(item)}
    </span>
  );
}

const ACTION =
  "inline-flex items-center gap-1 rounded-md px-2 py-1 text-[12.5px] font-medium text-muted hover:bg-surface-muted hover:text-fg";
const NUM = "px-3 py-2.5 text-right tabular whitespace-nowrap";
const NUM_TH = cn(TH, "px-3 text-right");

type Open =
  | null
  | { kind: "new" }
  | { kind: "opening" }
  | { kind: "edit"; item: StockItemRow }
  | { kind: "delete"; item: StockItemRow };

/** Why S1 refused (422 as-at outside the FY), else null. */
function stockRefusal(err: unknown): string | null {
  if (!(err instanceof ApiError) || err.status !== 422) return null;
  return typeof err.detail === "string" ? err.detail : err.message;
}

/** "How this figure is worked out" — words around S1's own numbers only. */
function Explainer({
  item,
  stock,
  filtered,
}: {
  item: StockItemRow;
  stock: StockList;
  /** a group filter is on: the list isn't the whole of the stock */
  filtered: boolean;
}) {
  const u = item.unit;
  return (
    <Panel title={`How the ${item.name} figure is worked out`}>
      <div className="space-y-1.5 text-[13.5px] text-fg">
        <p>
          Opening{" "}
          <b>
            {formatQty(item.open_qty)} {u}
          </b>{" "}
          worth {formatValue(item.open_value)}, plus purchases{" "}
          <b>
            {formatQty(item.pur_qty)} {u}
          </b>{" "}
          worth {formatValue(item.pur_value)} (taxable value, GST excluded).
        </p>
        {item.avg_cost === null ? (
          <p>Nothing is available yet, so there is no average cost.</p>
        ) : (
          <p>
            Weighted average cost = total cost ÷ units available ={" "}
            <b>{formatRate(item.avg_cost)}</b> per {u}.
          </p>
        )}
        <p>
          Sold{" "}
          <b>
            {formatQty(item.sold_qty)} {u}
          </b>
          , leaving{" "}
          <b>
            {formatQty(item.close_qty)} {u}
          </b>
          .{" "}
          {item.status === "negative" ? (
            "That is below zero, so its closing value counts as ₹0."
          ) : (
            <>
              Closing value <b>{formatValue(item.close_value)}</b>.
            </>
          )}
        </p>
        {!filtered && (
          <p className="text-[12.5px] text-muted">
            Total closing stock {formatValue(stock.totals.close_value)} as at{" "}
            {stock.as_of} ({stock.fy_label}). This is the figure the Profit &amp;
            Loss and Balance Sheet use.
          </p>
        )}
      </div>
    </Panel>
  );
}

/** Stock items (S1): per-item figures as the server values them. */
export function StockItemsView() {
  const { activeCompany } = useAuth();
  const enabled = useStockEnabled();
  const access = useStockAccess();
  const years = useFinancialYears();
  const [fy, setFy] = useState("");
  const [asOf, setAsOf] = useState("");
  const [query, setQuery] = useState("");
  const [selected, setSelected] = useState<string | null>(null);
  const [open, setOpen] = useState<Open>(null);
  const [group, setGroup] = useState("");
  const groups = useStockGroups(enabled === true);
  const groupNodes = stockGroupTree(groups.data ?? []);
  // a filter left over from another company (or a deleted group) is dropped
  const groupId = groupNodes.some((n) => n.group.id === group) ? group : "";
  const period = { fyId: fy || null, asOf: asOf || null };
  const stock = useStockItems(
    groupId ? { ...period, groupId } : period,
    enabled === true,
  );
  // mappings name any item, whatever the list is filtered to
  const allItems = useStockItems(period, enabled === true).data?.items;
  const data = stock.data;
  const fyId = data?.fy_id ?? null;
  const noYear =
    (years.data && years.data.length === 0) || isNoYear(stock.error);
  const refusal = stockRefusal(stock.error);
  const canWrite = access.writeItems;
  const canCreate = access.createItems;

  const rows = data ? filterStock(data.items, query) : [];
  const current =
    data?.items.find((i) => i.id === selected) ?? data?.items[0] ?? null;

  let body: React.ReactNode;
  if (!activeCompany)
    body = (
      <Card>
        <NoCompany />
      </Card>
    );
  else if (enabled === false)
    body = (
      <Card>
        <StockOff
          what="items"
          note="Existing stock is still valued and carried at year end."
        />
      </Card>
    );
  else if (noYear)
    body = (
      <Card>
        <NoYear what="yet, so there is no stock to value" />
      </Card>
    );
  else if (refusal) body = <Notice tone="bad">{refusal}</Notice>;
  else if (stock.isError)
    body = (
      <Card>
        <ErrorPanel what="the stock items" onRetry={() => stock.refetch()} />
      </Card>
    );
  else if (stock.isLoading || !data)
    body = (
      <Card>
        <TableSkeleton rows={5} />
      </Card>
    );
  else if (data.items.length === 0 && groupId)
    body = (
      <Card>
        <EmptyPanel icon={Package} title="No items in this group">
          Choose another group, or All groups.
        </EmptyPanel>
      </Card>
    );
  else if (data.items.length === 0)
    body = (
      <Card>
        <EmptyPanel
          icon={Package}
          title="No stock items yet"
          action={
            canCreate && (
              <Button size="sm" onClick={() => setOpen({ kind: "new" })}>
                <Plus className="size-4" /> Add item
              </Button>
            )
          }
        >
          Add the goods you buy and sell. Purchases and sales with items then
          move their quantities; closing stock is valued at weighted average.
        </EmptyPanel>
      </Card>
    );
  else
    body = (
      <>
        {data.negative_count > 0 && (
          <div
            role="status"
            className="flex items-center gap-2 rounded-lg bg-danger-bg px-3.5 py-2.5 text-[13px] text-danger-fg"
          >
            <TriangleAlert className="size-4 shrink-0" />
            {negativeBanner(data.negative_count)}
          </div>
        )}
        <SearchBox
          value={query}
          onChange={setQuery}
          placeholder="Search items or HSN/SAC"
          label="Search stock items"
        />
        <Card>
          <div className="overflow-x-auto">
            <table className="w-full text-[13px]" aria-label="Stock items">
              <thead>
                <tr className={THEAD_ROW}>
                  <th className={cn(TH, "px-3")}>Item</th>
                  <th className={cn(TH, "px-3")}>Group</th>
                  <th className={cn(TH, "px-3")}>HSN/SAC</th>
                  <th className={cn(TH, "px-3")}>Unit</th>
                  <th className={NUM_TH}>Open qty</th>
                  <th className={NUM_TH}>Open value</th>
                  <th className={NUM_TH}>Purch qty</th>
                  <th className={NUM_TH}>Purch value</th>
                  <th className={NUM_TH}>Sold qty</th>
                  <th className={NUM_TH}>Close qty</th>
                  <th className={NUM_TH}>Avg cost</th>
                  <th className={NUM_TH}>Close value</th>
                  <th className={cn(TH, "px-3")}>Status</th>
                  <th className={cn(TH, "px-3")}>
                    <span className="sr-only">Actions</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {rows.length === 0 && (
                  <tr>
                    <td
                      colSpan={14}
                      className="px-4 py-4 text-[13px] text-muted"
                    >
                      No items match “{query.trim()}”.
                    </td>
                  </tr>
                )}
                {rows.map((i) => (
                  <tr
                    key={i.id}
                    data-item={i.id}
                    aria-selected={current?.id === i.id}
                    onClick={() => setSelected(i.id)}
                    className={cn(
                      "cursor-pointer border-b border-line-soft last:border-0 hover:bg-surface-muted",
                      current?.id === i.id && "bg-brand-subtle/50",
                    )}
                  >
                    <td className="px-3 py-2.5">
                      <Link
                        href={movementsHref(i.id, { fy: fyId })}
                        onClick={(e) => e.stopPropagation()}
                        className="font-semibold text-fg hover:text-brand"
                      >
                        {i.name}
                      </Link>
                      <span className="ml-1.5 text-[11.5px] text-muted-2">
                        {formatGstRate(i.gst_rate)}
                      </span>
                    </td>
                    <td className="px-3 py-2.5 text-[12.5px] text-muted">
                      {i.group_name || "—"}
                    </td>
                    <td className="px-3 py-2.5 font-mono text-[12px] text-muted">
                      {i.hsn_sac || "—"}
                    </td>
                    <td className="px-3 py-2.5 text-muted">{i.unit}</td>
                    <td className={NUM}>{formatQty(i.open_qty)}</td>
                    <td className={NUM}>{formatValue(i.open_value)}</td>
                    <td className={NUM}>{formatQty(i.pur_qty)}</td>
                    <td className={NUM}>{formatValue(i.pur_value)}</td>
                    <td className={NUM}>{formatQty(i.sold_qty)}</td>
                    <td
                      className={cn(
                        NUM,
                        "font-semibold",
                        i.status === "negative" && "text-danger-fg",
                      )}
                    >
                      {formatQty(i.close_qty)}
                    </td>
                    <td className={NUM}>{formatRate(i.avg_cost)}</td>
                    <td className={cn(NUM, "font-semibold")}>
                      {formatValue(i.close_value)}
                    </td>
                    <td className="px-3 py-2.5">
                      <StockStatusPill item={i} />
                    </td>
                    <td
                      className="whitespace-nowrap px-2 py-2 text-right"
                      onClick={(e) => e.stopPropagation()}
                    >
                      <Link
                        href={movementsHref(i.id, { fy: fyId })}
                        className={ACTION}
                        aria-label={`Movements of ${i.name}`}
                      >
                        <History className="size-3.5" /> Movements
                      </Link>
                      {canWrite && (
                        <button
                          type="button"
                          className={ACTION}
                          aria-label={`Edit ${i.name}`}
                          onClick={() => setOpen({ kind: "edit", item: i })}
                        >
                          <Pencil className="size-3.5" /> Edit
                        </button>
                      )}
                      {canWrite && i.can_delete && (
                        <button
                          type="button"
                          className={cn(ACTION, "hover:text-danger-fg")}
                          aria-label={`Delete ${i.name}`}
                          onClick={() => setOpen({ kind: "delete", item: i })}
                        >
                          <Trash2 className="size-3.5" /> Delete
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
              {!groupId && (
                <tfoot>
                  <tr className="border-t border-border bg-surface-muted font-semibold">
                    <td className="px-3 py-2.5" colSpan={5}>
                      Total
                    </td>
                    <td className={NUM}>{formatValue(data.totals.open_value)}</td>
                    <td />
                    <td className={NUM}>{formatValue(data.totals.pur_value)}</td>
                    <td colSpan={3} />
                    <td className={NUM}>
                      {formatValue(data.totals.close_value)}
                    </td>
                    <td colSpan={2} />
                  </tr>
                </tfoot>
              )}
            </table>
          </div>
        </Card>
        {current && (
          <Explainer item={current} stock={data} filtered={!!groupId} />
        )}
      </>
    );

  const close = () => setOpen(null);
  const showControls = !!activeCompany && enabled !== false && !noYear;

  return (
    <div className="space-y-5">
      <BooksHeader
        eyebrow="Masters"
        title="Stock items"
        aside={
          showControls && (
            <>
              {years.data && years.data.length > 0 && (
                <FySelect
                  years={years.data}
                  value={fy || (fyId ?? "")}
                  onChange={(v) => {
                    setFy(v);
                    setAsOf(""); // as-at must lie in the chosen year
                  }}
                />
              )}
              {groupNodes.length > 0 && (
                <select
                  aria-label="Stock group"
                  name="group"
                  value={groupId}
                  onChange={(e) => setGroup(e.target.value)}
                  className={SELECT}
                >
                  <option value="">All groups</option>
                  {stockGroupOptions(groupNodes).map((o) => (
                    <option key={o.value} value={o.value}>
                      {o.label}
                    </option>
                  ))}
                </select>
              )}
              <label className="flex items-center gap-1.5 text-[12.5px] text-muted">
                As at
                <input
                  type="date"
                  name="as_of"
                  aria-label="As at"
                  value={asOf || (data?.as_of ?? "")}
                  onChange={(e) => setAsOf(e.target.value)}
                  className={SELECT}
                />
              </label>
              <Button
                size="sm"
                variant="outline"
                onClick={() => setOpen({ kind: "opening" })}
              >
                Opening stock
              </Button>
              {canCreate && (
                <Button size="sm" onClick={() => setOpen({ kind: "new" })}>
                  <Plus className="size-4" /> Add item
                </Button>
              )}
            </>
          )
        }
      >
        Closing = opening + purchases − sales, valued at weighted average cost
        for <b className="text-fg">{activeCompany?.name ?? "this company"}</b>.
        {!canCreate &&
          " Read-only — your role can view stock but not change it."}
        {canCreate &&
          !canWrite &&
          " You can add items; editing or deleting them needs a Masters role."}
      </BooksHeader>
      {body}
      {activeCompany && enabled === true && (
        <StockMappings items={allItems ?? []} />
      )}
      {open?.kind === "new" && <NewStockItemDialog onClose={close} />}
      {open?.kind === "edit" && (
        <EditStockItemDialog item={open.item} onClose={close} />
      )}
      {open?.kind === "delete" && (
        <DeleteStockItemDialog item={open.item} onClose={close} />
      )}
      {open?.kind === "opening" && <OpeningStockDialog onClose={close} />}
    </div>
  );
}
