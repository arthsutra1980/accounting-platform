"use client";

import { useState } from "react";
import { ArrowRightLeft, ListTree, Lock, Pencil, Plus, Trash2 } from "lucide-react";

import {
  BooksHeader,
  Card,
  EmptyPanel,
  ErrorPanel,
  NoCompany,
  TableSkeleton,
} from "@/components/books/page-parts";
import type { AccountGroup } from "@/lib/api/types";
import { useAuth } from "@/lib/auth/auth-context";
import { useCan } from "@/lib/auth/use-can";
import { useAccountGroups } from "@/lib/books-queries";
import { groupBlocked, groupTree } from "@/lib/masters";
import { cn } from "@/lib/utils";

import {
  DeleteGroupDialog,
  MoveGroupDialog,
  NewSubGroupDialog,
  RenameGroupDialog,
} from "./account-group-dialogs";
import { NaturePill } from "./chart-of-accounts";
import { TH, THEAD_ROW } from "./parts";
import { RowAction } from "./row-action";

type Open = null | {
  kind: "new" | "rename" | "move" | "delete";
  group: AccountGroup;
};

/**
 * Account groups (G1) as a tree. Built-in groups are locked (code finds them
 * by name) but still take sub-groups, except the ones G1 says can't. Changes
 * need `masters:write`.
 */
export function AccountGroupsView() {
  const { activeCompany } = useAuth();
  const canWrite = useCan("masters:write");
  const groups = useAccountGroups();
  const [open, setOpen] = useState<Open>(null);
  const close = () => setOpen(null);

  let body: React.ReactNode;
  if (!activeCompany) body = <NoCompany />;
  else if (groups.isError)
    body = (
      <ErrorPanel what="the account groups" onRetry={() => groups.refetch()} />
    );
  else if (groups.isLoading || !groups.data) body = <TableSkeleton rows={8} />;
  else if (groups.data.length === 0)
    body = (
      <EmptyPanel icon={ListTree} title="No account groups yet">
        The built-in groups appear once the company&apos;s books are set up.
      </EmptyPanel>
    );
  else
    body = (
      <div className="overflow-x-auto">
        <table className="w-full text-[13.5px]" aria-label="Account groups">
          <thead>
            <tr className={THEAD_ROW}>
              <th className={TH}>Group</th>
              <th className={TH}>Nature</th>
              <th className={cn(TH, "text-right")}>Ledgers</th>
              <th className={cn(TH, "text-right")}>Sub-groups</th>
              {canWrite && (
                <th className={TH}>
                  <span className="sr-only">Actions</span>
                </th>
              )}
            </tr>
          </thead>
          <tbody>
            {groupTree(groups.data).map(({ group: g, depth }) => (
              <tr
                key={g.id}
                data-group={g.id}
                data-depth={depth}
                className="border-b border-line-soft last:border-0 hover:bg-surface-muted"
              >
                <td className="px-4 py-2.5">
                  <span
                    className="inline-flex items-center gap-1.5"
                    style={{ paddingLeft: depth * 20 }}
                  >
                    <span
                      className={cn("text-fg", depth === 0 && "font-semibold")}
                    >
                      {g.name}
                    </span>
                    {g.is_system && (
                      <span
                        role="img"
                        aria-label="Built-in"
                        title="Built-in"
                        className="text-muted-2"
                      >
                        <Lock className="size-3.5" />
                      </span>
                    )}
                  </span>
                </td>
                <td className="px-4 py-2.5">
                  <NaturePill nature={g.nature} />
                </td>
                <td className="px-4 py-2.5 text-right tabular">
                  {g.ledger_count}
                </td>
                <td className="px-4 py-2.5 text-right tabular">
                  {g.child_count}
                </td>
                {canWrite && (
                  <td className="whitespace-nowrap px-4 py-2 text-right">
                    <RowAction
                      icon={Plus}
                      label="New sub-group"
                      name={g.name}
                      reason={groupBlocked.newChild(g)}
                      onClick={() => setOpen({ kind: "new", group: g })}
                    />
                    {!g.is_system && (
                      <>
                        <RowAction
                          icon={Pencil}
                          label="Rename"
                          name={g.name}
                          onClick={() => setOpen({ kind: "rename", group: g })}
                        />
                        <RowAction
                          icon={ArrowRightLeft}
                          label="Move"
                          name={g.name}
                          reason={groupBlocked.move(g)}
                          onClick={() => setOpen({ kind: "move", group: g })}
                        />
                        <RowAction
                          icon={Trash2}
                          label="Delete"
                          name={g.name}
                          danger
                          reason={groupBlocked.remove(g)}
                          onClick={() => setOpen({ kind: "delete", group: g })}
                        />
                      </>
                    )}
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
      <BooksHeader eyebrow="Masters" title="Account groups">
        The groups ledgers of{" "}
        <b className="text-fg">{activeCompany?.name ?? "this company"}</b> sit
        under. Built-in groups are fixed; your own groups go under them.
        {!canWrite && " Read-only — your role can view groups but not change them."}
      </BooksHeader>
      <Card>{body}</Card>
      {open?.kind === "new" && (
        <NewSubGroupDialog parent={open.group} onClose={close} />
      )}
      {open?.kind === "rename" && (
        <RenameGroupDialog group={open.group} onClose={close} />
      )}
      {open?.kind === "move" && (
        <MoveGroupDialog
          group={open.group}
          groups={groups.data ?? []}
          onClose={close}
        />
      )}
      {open?.kind === "delete" && (
        <DeleteGroupDialog group={open.group} onClose={close} />
      )}
    </div>
  );
}
