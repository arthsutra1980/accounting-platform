"use client";

import { useState } from "react";
import { Boxes, Pencil, Plus, Trash2 } from "lucide-react";

import {
  BooksHeader,
  Card,
  EmptyPanel,
  ErrorPanel,
  NoCompany,
  TableSkeleton,
} from "@/components/books/page-parts";
import { Button } from "@/components/ui/button";
import type { StockGroup } from "@/lib/api/types";
import { useAuth } from "@/lib/auth/auth-context";
import { useCan } from "@/lib/auth/use-can";
import { formatGstRate } from "@/lib/stock";
import { deleteBlocked, plainRate, stockGroupTree } from "@/lib/stock-groups";
import { useStockEnabled, useStockGroups } from "@/lib/stock-queries";
import { cn } from "@/lib/utils";

import { TH, THEAD_ROW } from "./parts";
import { RowAction } from "./row-action";
import {
  DeleteStockGroupDialog,
  EditStockGroupDialog,
  NewStockGroupDialog,
} from "./stock-group-dialogs";
import { StockOff } from "./stock-off";

type Open =
  | null
  | { kind: "new" }
  | { kind: "edit"; group: StockGroup }
  | { kind: "delete"; group: StockGroup };

/** Stock groups (SG1) as a tree; changes need `masters:write`. */
export function StockGroupsView() {
  const { activeCompany } = useAuth();
  const canWrite = useCan("masters:write");
  const enabled = useStockEnabled();
  const groups = useStockGroups(enabled === true);
  const [open, setOpen] = useState<Open>(null);
  const close = () => setOpen(null);
  const showControls = !!activeCompany && enabled === true && canWrite;
  const newButton = showControls && (
    <Button size="sm" onClick={() => setOpen({ kind: "new" })}>
      <Plus className="size-4" /> New group
    </Button>
  );

  let body: React.ReactNode;
  if (!activeCompany) body = <NoCompany />;
  else if (enabled === false) body = <StockOff what="groups" />;
  else if (groups.isError)
    body = (
      <ErrorPanel what="the stock groups" onRetry={() => groups.refetch()} />
    );
  else if (groups.isLoading || !groups.data) body = <TableSkeleton rows={5} />;
  else if (groups.data.length === 0)
    body = (
      <EmptyPanel icon={Boxes} title="No stock groups yet">
        Group related items, and give the group an HSN/SAC and GST rate for new
        items to start with.
      </EmptyPanel>
    );
  else
    body = (
      <div className="overflow-x-auto">
        <table className="w-full text-[13.5px]" aria-label="Stock groups">
          <thead>
            <tr className={THEAD_ROW}>
              <th className={TH}>Group</th>
              <th className={TH}>HSN/SAC</th>
              <th className={cn(TH, "text-right")}>GST %</th>
              <th className={cn(TH, "text-right")}>Items</th>
              <th className={cn(TH, "text-right")}>Sub-groups</th>
              {canWrite && (
                <th className={TH}>
                  <span className="sr-only">Actions</span>
                </th>
              )}
            </tr>
          </thead>
          <tbody>
            {stockGroupTree(groups.data).map(({ group: g, depth }) => (
              <tr
                key={g.id}
                data-group={g.id}
                data-depth={depth}
                className="border-b border-line-soft last:border-0 hover:bg-surface-muted"
              >
                <td className="px-4 py-2.5">
                  <span
                    className={cn("text-fg", depth === 0 && "font-semibold")}
                    style={{ paddingLeft: depth * 20 }}
                  >
                    {g.name}
                  </span>
                </td>
                <td className="px-4 py-2.5 font-mono text-[12px] text-muted">
                  {g.hsn_sac || "—"}
                </td>
                <td className="px-4 py-2.5 text-right tabular">
                  {formatGstRate(plainRate(g.gst_rate))}
                </td>
                <td className="px-4 py-2.5 text-right tabular">
                  {g.item_count}
                </td>
                <td className="px-4 py-2.5 text-right tabular">
                  {g.child_count}
                </td>
                {canWrite && (
                  <td className="whitespace-nowrap px-4 py-2 text-right">
                    <RowAction
                      icon={Pencil}
                      label="Edit"
                      name={g.name}
                      onClick={() => setOpen({ kind: "edit", group: g })}
                    />
                    <RowAction
                      icon={Trash2}
                      label="Delete"
                      name={g.name}
                      danger
                      reason={deleteBlocked(g)}
                      onClick={() => setOpen({ kind: "delete", group: g })}
                    />
                  </td>
                )}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    );

  return (
    <div className="space-y-5">
      <BooksHeader eyebrow="Masters" title="Stock groups" aside={newButton}>
        Groups for the stock items of{" "}
        <b className="text-fg">{activeCompany?.name ?? "this company"}</b>. A
        group&apos;s HSN/SAC and GST rate are copied into items created in it.
        {!canWrite && " Read-only — your role can view groups but not change them."}
      </BooksHeader>
      <Card>{body}</Card>
      {open?.kind === "new" && (
        <NewStockGroupDialog groups={groups.data ?? []} onClose={close} />
      )}
      {open?.kind === "edit" && (
        <EditStockGroupDialog
          group={open.group}
          groups={groups.data ?? []}
          onClose={close}
        />
      )}
      {open?.kind === "delete" && (
        <DeleteStockGroupDialog group={open.group} onClose={close} />
      )}
    </div>
  );
}
