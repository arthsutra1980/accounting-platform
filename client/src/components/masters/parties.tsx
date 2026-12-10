"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { Pencil, Plus, Trash2 } from "lucide-react";

import {
  BooksHeader,
  Card,
  ErrorPanel,
  NoCompany,
  TableSkeleton,
} from "@/components/books/page-parts";
import { Button } from "@/components/ui/button";
import type { PartyPosition, PartyRow } from "@/lib/api/types";
import { useAuth } from "@/lib/auth/auth-context";
import { useCan } from "@/lib/auth/use-can";
import { useFinancialYears } from "@/lib/books-queries";
import { isNoYear, POSITION_LABEL, statementHref } from "@/lib/masters";
import { useParties } from "@/lib/masters-queries";
import { cn } from "@/lib/utils";

import {
  DeletePartyDialog,
  EditPartyDialog,
  NewPartyDialog,
} from "./party-dialogs";
import { FySelect, Net, NoYear, PILL, TH, THEAD_ROW } from "./parts";

const POSITION_TONE: Record<PartyPosition, string> = {
  owes_us: "bg-dr-soft text-dr",
  we_owe: "bg-cr-soft text-cr",
  advance_received: "bg-warning-bg text-warning-fg",
  advance_paid: "bg-warning-bg text-warning-fg",
  settled: "bg-surface-muted text-muted",
};

export function PositionPill({ position }: { position: PartyPosition }) {
  return (
    <span className={cn(PILL, POSITION_TONE[position] ?? "bg-surface-muted text-muted")}>
      {POSITION_LABEL[position] ?? position}
    </span>
  );
}

const ACTION =
  "inline-flex items-center gap-1 rounded-md px-2 py-1 text-[12.5px] font-medium text-muted hover:bg-surface-muted hover:text-fg";

type Open =
  | null
  | { kind: "new" }
  | { kind: "edit"; party: PartyRow; supplier: boolean }
  | { kind: "delete"; party: PartyRow };

/** Parties (M2): customers and suppliers as the server places them. */
export function PartiesView() {
  const router = useRouter();
  const { activeCompany } = useAuth();
  const canWrite = useCan("masters:write");
  const years = useFinancialYears();
  const [fy, setFy] = useState("");
  const [open, setOpen] = useState<Open>(null);
  const parties = useParties(fy || null);
  const fyId = parties.data?.fy_id ?? null;
  const noYear =
    (years.data && years.data.length === 0) || isNoYear(parties.error);

  const table = (rows: PartyRow[], label: string, supplier = false) => (
    <div className="overflow-x-auto">
      <table className="w-full text-[13.5px]" aria-label={label}>
        <thead>
          <tr className={THEAD_ROW}>
            <th className={TH}>Party</th>
            <th className={TH}>GSTIN</th>
            <th className={TH}>State</th>
            <th className={cn(TH, "text-right")}>Balance</th>
            <th className={TH}>Position</th>
            {canWrite && (
              <th className={TH}>
                <span className="sr-only">Actions</span>
              </th>
            )}
          </tr>
        </thead>
        <tbody>
          {rows.length === 0 && (
            <tr>
              <td colSpan={canWrite ? 6 : 5} className="px-4 py-4 text-[13px] text-muted">
                None yet.
              </td>
            </tr>
          )}
          {rows.map((p) => {
            const href = statementHref(p.ledger_id, { fy: fyId });
            return (
              <tr
                key={p.party_id}
                data-party={p.party_id}
                onClick={() => router.push(href)}
                className="cursor-pointer border-b border-line-soft last:border-0 hover:bg-surface-muted"
              >
                <td className="px-4 py-2.5">
                  <Link
                    href={href}
                    onClick={(e) => e.stopPropagation()}
                    className="font-semibold text-fg hover:text-brand"
                  >
                    {p.name}
                  </Link>
                </td>
                <td className="px-4 py-2.5 font-mono text-[12.5px] text-muted">
                  {p.gstin || "—"}
                </td>
                <td className="px-4 py-2.5 text-muted">
                  {p.state_name
                    ? `${p.state_name} (${p.state_code})`
                    : "—"}
                </td>
                <td className="px-4 py-2.5 text-right">
                  <Net value={p.closing_net} />
                </td>
                <td className="px-4 py-2.5">
                  <PositionPill position={p.position} />
                </td>
                {canWrite && (
                  <td
                    className="whitespace-nowrap px-4 py-2 text-right"
                    onClick={(e) => e.stopPropagation()}
                  >
                    <button
                      type="button"
                      className={ACTION}
                      aria-label={`Edit ${p.name}`}
                      onClick={() => setOpen({ kind: "edit", party: p, supplier })}
                    >
                      <Pencil className="size-3.5" /> Edit
                    </button>
                    {p.can_delete && (
                      <button
                        type="button"
                        className={cn(ACTION, "hover:text-danger-fg")}
                        aria-label={`Delete ${p.name}`}
                        onClick={() => setOpen({ kind: "delete", party: p })}
                      >
                        <Trash2 className="size-3.5" /> Delete
                      </button>
                    )}
                  </td>
                )}
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );

  let body: React.ReactNode;
  if (!activeCompany) body = <Card><NoCompany /></Card>;
  else if (noYear)
    body = (
      <Card>
        <NoYear what="yet, so there are no balances to show" />
      </Card>
    );
  else if (parties.isError)
    body = (
      <Card>
        <ErrorPanel what="the parties" onRetry={() => parties.refetch()} />
      </Card>
    );
  else if (parties.isLoading || !parties.data)
    body = (
      <Card>
        <TableSkeleton rows={6} />
      </Card>
    );
  else
    body = (
      <>
        <section className="space-y-2">
          <h2 className="font-display text-[17px] font-semibold">
            Customers · Sundry Debtors
          </h2>
          <Card>{table(parties.data.customers, "Customers")}</Card>
        </section>
        <section className="space-y-2">
          <h2 className="font-display text-[17px] font-semibold">
            Suppliers · Sundry Creditors
          </h2>
          <Card>{table(parties.data.suppliers, "Suppliers", true)}</Card>
        </section>
        <p className="text-[12.5px] text-muted">
          Click a party to open its ledger statement.
        </p>
      </>
    );

  const close = () => setOpen(null);

  return (
    <div className="space-y-5">
      <BooksHeader
        eyebrow="Masters"
        title="Parties"
        aside={
          <>
            {years.data && years.data.length > 0 && (
              <FySelect
                years={years.data}
                value={fy || (fyId ?? "")}
                onChange={setFy}
              />
            )}
            {canWrite && (
              <Button size="sm" onClick={() => setOpen({ kind: "new" })}>
                <Plus className="size-4" /> New party
              </Button>
            )}
          </>
        }
      >
        Customers and suppliers of{" "}
        <b className="text-fg">{activeCompany?.name ?? "this company"}</b>.
      </BooksHeader>
      {body}
      {open?.kind === "new" && <NewPartyDialog onClose={close} />}
      {open?.kind === "edit" && (
        <EditPartyDialog
          party={open.party}
          supplier={open.supplier}
          onClose={close}
        />
      )}
      {open?.kind === "delete" && (
        <DeletePartyDialog party={open.party} onClose={close} />
      )}
    </div>
  );
}
