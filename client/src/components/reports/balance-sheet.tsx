"use client";

import Link from "next/link";
import { CheckCircle2, TriangleAlert } from "lucide-react";
import { Fragment, useState } from "react";

import type {
  BalanceSheet,
  BalanceSheetGroup,
  BalanceSheetLedger,
} from "@/lib/api";
import { useAuth } from "@/lib/auth/auth-context";
import { useFinancialYears } from "@/lib/books-queries";
import { statementHref } from "@/lib/masters";
import { money } from "@/lib/money";
import { useBalanceSheet } from "@/lib/report-queries";
import { STOCK_HREF } from "@/lib/stock";
import { cn } from "@/lib/utils";

import {
  bsRows,
  bsStatus,
  groupLabel,
  ledgerLabel,
  partyLineLabel,
  profitLabel,
  type BsSide,
} from "./bs-model";
import { csvFilename, downloadCsv } from "./csv";
import { ExpandToggle } from "./expand-toggle";
import { magnitude } from "./figures";
import type { AsOfParams } from "./params";
import { ReportShell } from "./report-shell";
import { StockWarnings } from "./stock-warnings";

export const OPENING_BALANCES_HREF = "/settings?tab=opening-balances";

/** What a ledger line links to: its statement from the year's start to as-at. */
type LedgerLink = (ledger: BalanceSheetLedger) => string;

/**
 * Balance Sheet (R3), two columns. Moves between sides, party totals, profit,
 * totals and the balance check are the server's; as-at lives in the URL.
 */
export function BalanceSheetView({
  params,
  onChange,
}: {
  params: AsOfParams;
  onChange: (next: AsOfParams) => void;
}) {
  const { activeCompany } = useAuth();
  const years = useFinancialYears();
  const report = useBalanceSheet({ fyId: params.fy, asOf: params.as_of });

  return (
    <ReportShell
      title="Balance Sheet"
      what="the balance sheet"
      description={
        <>
          <b className="text-fg">{activeCompany?.name ?? "This company"}</b>.
          Assets = Liabilities + Capital + Profit, from posted entries and
          closing stock.
        </>
      }
      params={params}
      onChange={onChange}
      dates={[{ key: "as_of", label: "As at" }]}
      report={report}
      onCsv={(data) =>
        downloadCsv(
          csvFilename("balance-sheet", activeCompany?.name, data.as_of),
          bsRows(data)
        )
      }
    >
      {(data) => {
        const start = years.data?.find((y) => y.id === data.fy_id)?.start_date;
        const link: LedgerLink = (l) =>
          l.source === "stock_items"
            ? STOCK_HREF
            : statementHref(l.ledger_id, {
                fy: data.fy_id,
                from: start,
                to: data.as_of,
              });
        return (
          <>
            <StatusBanner data={data} />
            <StockWarnings
              notCounted={data.stock_not_counted}
              tracking={data.stock_tracking}
              closingStock={data.closing_stock}
            />
            <Columns data={data} link={link} />
          </>
        );
      }}
    </ReportShell>
  );
}

function StatusBanner({ data }: { data: BalanceSheet }) {
  const { kind, message } = bsStatus(data);
  const Icon = kind === "balanced" ? CheckCircle2 : TriangleAlert;
  return (
    <div className="border-b border-border px-4 py-3">
      <p
        data-status={kind}
        className={cn(
          "inline-flex items-start gap-1.5 rounded-xl px-3 py-1 text-[12.5px] font-medium",
          kind === "balanced" && "bg-success-bg text-success-fg",
          kind === "opening" && "bg-warning-bg text-warning-fg",
          kind === "unbalanced" && "bg-danger-bg text-danger-fg"
        )}
      >
        <Icon className="mt-0.5 size-3.5 shrink-0" />
        <span>{message}</span>
      </p>
      {kind === "opening" && (
        <Link
          href={OPENING_BALANCES_HREF}
          className="ml-2 text-[12.5px] font-semibold text-brand hover:underline print:hidden"
        >
          Open opening balances
        </Link>
      )}
    </div>
  );
}

const TD = "px-4 py-2.5";
const NUM = cn(TD, "tabular whitespace-nowrap text-right align-top");
const INDENT = ["pl-4", "pl-9", "pl-14", "pl-20"];

function Columns({ data, link }: { data: BalanceSheet; link: LedgerLink }) {
  const groups = (list: BalanceSheetGroup[], side: BsSide) =>
    list.map((g) => (
      <GroupRows
        // a group can be on a side twice only as its own and a moved node
        key={`${data.fy_id}-${g.group_id}-${g.moved}`}
        group={g}
        side={side}
        depth={0}
        link={link}
      />
    ));
  const loss = profitLabel(data.current_profit).startsWith("Less");
  return (
    <div className="grid divide-y divide-border lg:grid-cols-2 lg:divide-x lg:divide-y-0 print:grid-cols-2">
      <Column title="Equity & liabilities" total={data.equity_and_liabilities_total}>
        {groups(data.equity.groups, "liabilities")}
        <tr data-line="profit" className={cn("border-b border-line-soft", loss && "text-danger-fg")}>
          <td className={TD}>{profitLabel(data.current_profit)}</td>
          <td className={NUM}>{magnitude(data.current_profit)}</td>
        </tr>
        {groups(data.liabilities.groups, "liabilities")}
      </Column>
      <Column title="Assets" total={data.assets.total}>
        {groups(data.assets.groups, "assets")}
      </Column>
    </div>
  );
}

function Column({
  title,
  total,
  children,
}: {
  title: string;
  total: string;
  children: React.ReactNode;
}) {
  return (
    <div className="flex min-w-0 flex-col overflow-x-auto">
      <table className="h-full w-full text-[13.5px]" aria-label={title}>
        <thead>
          <tr className="border-b border-border text-left text-[12px] uppercase tracking-wide text-muted-2">
            <th className="px-4 py-3 font-semibold">{title}</th>
            <th className="px-4 py-3 text-right font-semibold">Amount</th>
          </tr>
        </thead>
        <tbody>
          {children}
          {/* takes up the slack so both totals sit on one line */}
          <tr aria-hidden className="h-full">
            <td colSpan={2} />
          </tr>
          <tr data-line="total" className="border-t-2 border-border bg-surface-muted font-semibold">
            <td className={TD}>Total</td>
            <td className={NUM}>{money(total).formatted}</td>
          </tr>
        </tbody>
      </table>
    </div>
  );
}

function GroupRows({
  group,
  side,
  depth,
  link,
}: {
  group: BalanceSheetGroup;
  side: BsSide;
  depth: number;
  link: LedgerLink;
}) {
  const [open, setOpen] = useState(false);
  const [partiesOpen, setPartiesOpen] = useState(false);
  const parties = group.ledgers.filter((l) => l.is_party);
  const others = group.ledgers.filter((l) => !l.is_party);
  return (
    <Fragment>
      <tr data-group={group.name} className="border-b border-line-soft">
        <td className={cn(TD, INDENT[depth], depth === 0 && "font-medium")}>
          <ExpandToggle open={open} onToggle={() => setOpen((o) => !o)}>
            {groupLabel(group, side)}
          </ExpandToggle>
        </td>
        <td className={cn(NUM, depth === 0 && "font-medium")}>
          {money(group.amount).formatted}
        </td>
      </tr>
      {open && (
        <>
          {others.map((l) => (
            <LedgerRow key={l.ledger_id} ledger={l} depth={depth + 1} link={link} />
          ))}
          {parties.length > 0 && (
            <tr data-parties={group.name} className="border-b border-line-soft">
              <td className={cn(TD, INDENT[depth + 1])}>
                <ExpandToggle open={partiesOpen} onToggle={() => setPartiesOpen((o) => !o)}>
                  {partyLineLabel(side, group.moved, parties.length)}
                </ExpandToggle>
              </td>
              <td className={NUM}>{money(group.party_total).formatted}</td>
            </tr>
          )}
          {partiesOpen &&
            parties.map((l) => (
              <LedgerRow key={l.ledger_id} ledger={l} depth={depth + 2} link={link} />
            ))}
          {group.children.map((c) => (
            <GroupRows
              key={`${c.group_id}-${c.moved}`}
              group={c}
              side={side}
              depth={depth + 1}
              link={link}
            />
          ))}
        </>
      )}
    </Fragment>
  );
}

function LedgerRow({
  ledger,
  depth,
  link,
}: {
  ledger: BalanceSheetLedger;
  depth: number;
  link: LedgerLink;
}) {
  return (
    <tr data-ledger={ledger.name} className="border-b border-line-soft">
      <td className={cn(TD, INDENT[depth])}>
        <Link href={link(ledger)} className="text-fg hover:text-brand">
          {ledgerLabel(ledger)}
        </Link>
      </td>
      <td className={cn(NUM, "text-muted")}>{money(ledger.amount).formatted}</td>
    </tr>
  );
}
