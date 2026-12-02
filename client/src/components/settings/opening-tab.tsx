"use client";

import Link from "next/link";
import { useState } from "react";
import { Loader2, Package, Save } from "lucide-react";

import { Amount } from "@/components/books/amount";
import { BalancedBadge } from "@/components/books/pills";
import { ErrorPanel, TableSkeleton } from "@/components/books/page-parts";
import { FIELD, Select } from "@/components/entry/fields";
import { NewLedgerDialog } from "@/components/entry/new-ledger-dialog";
import { Button } from "@/components/ui/button";
import type { FinancialYear, Ledger, OpeningBalances } from "@/lib/api/types";
import { useCan } from "@/lib/auth/use-can";
import {
  useCompany,
  useFinancialYears,
  useLedgers,
  useOpeningBalances,
  useSetOpeningBalances,
} from "@/lib/books-queries";
import {
  isStockOpeningLine,
  openingAmounts,
  openingLedgerGroups,
  toOpeningInput,
  type OpeningAmounts,
} from "@/lib/settings";
import { money } from "@/lib/money";
import { STOCK_HREF } from "@/lib/stock";
import { cn } from "@/lib/utils";

import { Notice, Panel } from "./parts";

type NewKind = "bank" | "customer" | "supplier";

/** Default: the company's earliest year (the only one openings are typed for). */
function defaultYear(years: FinancialYear[], earliestId: string | null) {
  return (
    years.find((y) => y.id === earliestId) ??
    years.find((y) => y.is_earliest) ??
    years[0] ??
    null
  );
}

export function OpeningTab() {
  const company = useCompany();
  const years = useFinancialYears();
  const [picked, setPicked] = useState<string | null>(null);

  if (company.isError || years.isError)
    return (
      <Panel>
        <ErrorPanel
          what="the financial years"
          onRetry={() => {
            company.refetch();
            years.refetch();
          }}
        />
      </Panel>
    );
  if (!company.data || !years.data) return <TableSkeleton rows={4} />;

  const list = [...years.data].sort((a, b) =>
    a.start_date.localeCompare(b.start_date)
  );
  const fy =
    list.find((y) => y.id === picked) ??
    defaultYear(list, company.data.books.earliest_fy_id);
  if (!fy)
    return (
      <Panel>
        <Notice>
          Set up the books first (Financial years tab) — opening balances belong
          to the first financial year.
        </Notice>
      </Panel>
    );

  return (
    <Panel
      title="Opening balances"
      aside={
        <div className="w-44">
          <Select
            name="openingFy"
            value={fy.id}
            onChange={setPicked}
            options={list.map((y) => ({ value: y.id, label: y.label }))}
          />
        </div>
      }
    >
      <OpeningForYear fy={fy} />
    </Panel>
  );
}

function OpeningForYear({ fy }: { fy: FinancialYear }) {
  const opening = useOpeningBalances(fy.id);
  const ledgers = useLedgers();
  const canManage = useCan("periods:manage");

  if (opening.isError || ledgers.isError)
    return (
      <ErrorPanel
        what="the opening balances"
        onRetry={() => {
          opening.refetch();
          ledgers.refetch();
        }}
      />
    );
  if (!opening.data || !ledgers.data) return <TableSkeleton rows={5} />;
  const o = opening.data;

  if (!o.editable || !canManage)
    return (
      <div className="space-y-3">
        {!o.editable && o.reason_not_editable && (
          <Notice>{o.reason_not_editable}</Notice>
        )}
        {o.lines.length === 0 ? (
          <p className="py-4 text-center text-[13px] text-muted">
            No opening balances for {fy.label}.
          </p>
        ) : (
          <OpeningSummary opening={o} />
        )}
      </div>
    );

  // remount on every server answer, so the inputs show what was saved
  return (
    <OpeningEditor
      key={`${o.voucher_id ?? "none"}-${o.total_debit}-${o.total_credit}`}
      fy={fy}
      opening={o}
      ledgers={ledgers.data}
    />
  );
}

/** The read-only marker on the Stock-in-Hand line (S8 `source`). */
function FromStockItems() {
  return (
    <Link
      href={STOCK_HREF}
      className="ml-2 inline-flex items-center gap-1 text-[11.5px] font-medium text-brand hover:underline"
    >
      <Package className="size-3" /> From stock items
    </Link>
  );
}

/** The server's lines, totals and difference — rendered, never computed. */
function OpeningSummary({ opening }: { opening: OpeningBalances }) {
  const d = opening.difference;
  const balanced = !!money(d.debit)?.isZero && !!money(d.credit)?.isZero;
  return (
    <div className="overflow-x-auto rounded-lg border border-border">
      <table className="w-full text-[13px]">
        <thead>
          <tr className="border-b border-border text-left text-[11.5px] uppercase tracking-wide text-muted-2">
            <th className="px-3 py-2 font-semibold">Ledger</th>
            <th className="px-3 py-2 text-right font-semibold">Debit</th>
            <th className="px-3 py-2 text-right font-semibold">Credit</th>
          </tr>
        </thead>
        <tbody>
          {opening.lines.map((l) => (
            <tr
              key={l.ledger_id}
              data-stock-line={isStockOpeningLine(l) || undefined}
              className="border-b border-line-soft"
            >
              <td className="px-3 py-2">
                {l.ledger_name}
                {isStockOpeningLine(l) && <FromStockItems />}
              </td>
              <td className="px-3 py-2 text-right">
                <Amount value={l.debit} side="dr" />
              </td>
              <td className="px-3 py-2 text-right">
                <Amount value={l.credit} side="cr" />
              </td>
            </tr>
          ))}
        </tbody>
        <tfoot>
          <tr className="border-t border-border bg-surface-muted font-semibold">
            <td className="px-3 py-2">Total</td>
            <td className="px-3 py-2 text-right" data-total="debit">
              <Amount value={opening.total_debit} />
            </td>
            <td className="px-3 py-2 text-right" data-total="credit">
              <Amount value={opening.total_credit} />
            </td>
          </tr>
          <tr data-difference className="bg-surface-muted">
            <td className="px-3 py-2">
              <span className="mr-2">{d.ledger_name}</span>
              {balanced && <BalancedBadge balanced />}
            </td>
            <td className="px-3 py-2 text-right">
              <Amount value={d.debit} side="dr" />
            </td>
            <td className="px-3 py-2 text-right">
              <Amount value={d.credit} side="cr" />
            </td>
          </tr>
        </tfoot>
      </table>
    </div>
  );
}

function OpeningEditor({
  fy,
  opening,
  ledgers,
}: {
  fy: FinancialYear;
  opening: OpeningBalances;
  ledgers: Ledger[];
}) {
  const save = useSetOpeningBalances(fy.id);
  const [amounts, setAmounts] = useState<OpeningAmounts>(() =>
    openingAmounts(opening)
  );
  const [error, setError] = useState<string | null>(null);
  const [creating, setCreating] = useState<NewKind | null>(null);
  const groups = openingLedgerGroups(ledgers, opening.difference.ledger_id);
  const stockLine = opening.lines.find(isStockOpeningLine);

  const set = (ledgerId: string, side: "debit" | "credit", value: string) =>
    setAmounts((a) => ({
      ...a,
      [ledgerId]: {
        ...(a[ledgerId] ?? { debit: "", credit: "" }),
        [side]: value,
      },
    }));

  function submit(e: React.FormEvent) {
    e.preventDefault();
    const names = new Map(ledgers.map((l) => [l.id, l.name]));
    const built = toOpeningInput(amounts, names);
    if ("error" in built) return setError(built.error);
    setError(null);
    save.mutate(built.input, {
      onSuccess: (o) => o.kind === "refused" && setError(o.message),
    });
  }

  return (
    <>
      <form onSubmit={submit} className="space-y-4">
        <p className="text-[13px] text-muted">
          Balances on <b className="text-fg">{fy.start_date}</b>, the first day
          of {fy.label}. Enter what each account held; if the debits and credits
          don&apos;t match, the gap is posted to{" "}
          <b>Opening Balance Difference</b> so you can finish later.
        </p>
        <div className="overflow-x-auto rounded-lg border border-border">
          <table className="w-full text-[13px]">
            <thead>
              <tr className="border-b border-border text-left text-[11.5px] uppercase tracking-wide text-muted-2">
                <th className="px-3 py-2 font-semibold">Ledger</th>
                <th className="w-40 px-3 py-2 text-right font-semibold">
                  Debit (₹)
                </th>
                <th className="w-40 px-3 py-2 text-right font-semibold">
                  Credit (₹)
                </th>
              </tr>
            </thead>
            {stockLine && (
              <tbody data-group="stock">
                <tr className="bg-surface-muted">
                  <th
                    colSpan={3}
                    className="px-3 py-1.5 text-left text-[11.5px] font-semibold uppercase tracking-wide text-muted"
                  >
                    Stock
                  </th>
                </tr>
                <tr data-stock-line className="border-b border-line-soft">
                  <td className="px-3 py-1.5">
                    {stockLine.ledger_name}
                    <FromStockItems />
                  </td>
                  <td className="px-3 py-1.5 text-right">
                    <Amount value={stockLine.debit} side="dr" />
                  </td>
                  <td className="px-3 py-1.5 text-right">
                    <Amount value={stockLine.credit} side="cr" />
                  </td>
                </tr>
              </tbody>
            )}
            {groups.map((g) => (
              <tbody key={g.id} data-group={g.id}>
                <tr className="bg-surface-muted">
                  <th
                    colSpan={3}
                    className="px-3 py-1.5 text-left text-[11.5px] font-semibold uppercase tracking-wide text-muted"
                  >
                    {g.label}
                  </th>
                </tr>
                {g.ledgers.map((l) => (
                  <tr key={l.id} className="border-b border-line-soft">
                    <td className="px-3 py-1.5">
                      {l.name}
                      <span className="ml-1.5 text-[11.5px] text-muted-2">
                        {l.group_name}
                      </span>
                    </td>
                    {(["debit", "credit"] as const).map((side) => (
                      <td key={side} className="px-3 py-1.5">
                        <input
                          name={`${side}-${l.id}`}
                          aria-label={`${l.name} ${side}`}
                          inputMode="decimal"
                          placeholder="0.00"
                          value={amounts[l.id]?.[side] ?? ""}
                          onChange={(e) => set(l.id, side, e.target.value)}
                          className={cn(FIELD, "h-8 text-right tabular")}
                        />
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            ))}
          </table>
        </div>

        <div className="flex flex-wrap gap-3 text-[12.5px]">
          {(["bank", "customer", "supplier"] as const).map((kind) => (
            <button
              key={kind}
              type="button"
              data-new-ledger={kind}
              onClick={() => setCreating(kind)}
              className="font-medium text-brand hover:underline"
            >
              ＋ New {kind === "bank" ? "bank account" : kind}
            </button>
          ))}
        </div>

        {opening.voucher_id && (
          <div className="space-y-2">
            <h3 className="text-[13px] font-semibold">As saved</h3>
            <OpeningSummary opening={opening} />
          </div>
        )}

        {error && <Notice tone="bad">{error}</Notice>}
        <div className="flex justify-end">
          <Button type="submit" disabled={save.isPending}>
            {save.isPending ? (
              <Loader2 className="size-4 animate-spin" />
            ) : (
              <Save className="size-4" />
            )}
            Save opening balances
          </Button>
        </div>
      </form>
      {/* outside the form: the dialog has a form of its own */}
      {creating && (
        <NewLedgerDialog
          kind={creating}
          onCreated={() => undefined}
          onClose={() => setCreating(null)}
        />
      )}
    </>
  );
}
