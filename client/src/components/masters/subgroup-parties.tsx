"use client";

import Link from "next/link";
import { useState } from "react";
import { TriangleAlert, Users } from "lucide-react";

import {
  BooksHeader,
  Card,
  EmptyPanel,
  ErrorPanel,
  NoCompany,
  TableSkeleton,
} from "@/components/books/page-parts";
import { useAuth } from "@/lib/auth/auth-context";
import {
  useAccountGroups,
  useFinancialYears,
  useLedgers,
} from "@/lib/books-queries";
import {
  filterParties,
  isNoYear,
  PARTY_SUBGROUPS,
  type StatementParams,
} from "@/lib/masters";
import { useParties } from "@/lib/masters-queries";
import { cn } from "@/lib/utils";

import { PositionPill } from "./parties";
import { FySelect, Net, NoYear, SearchBox, TH, THEAD_ROW } from "./parts";

const NAME = "text-left font-semibold text-fg hover:text-brand";
const ROW =
  "cursor-pointer border-b border-line-soft last:border-0 hover:bg-surface-muted";

/**
 * The Ledger page while a party sub-group is picked (ADR-0036): its parties
 * with M2's balances. Picking a row opens that ledger's statement.
 */
export function SubgroupParties({
  params,
  onChange,
  picker,
}: {
  params: StatementParams;
  onChange: (next: StatementParams) => void;
  /** the page's ledger picker, kept in the header */
  picker: React.ReactNode;
}) {
  const { activeCompany } = useAuth();
  const years = useFinancialYears();
  const ledgers = useLedgers();
  const groups = useAccountGroups();
  const parties = useParties(params.fy || null);
  const [query, setQuery] = useState("");

  const group = groups.data?.find((g) => g.id === params.group);
  const parent = groups.data?.find((g) => g.id === group?.parent_id);
  // which M2 list: the sub-group holding that control ledger
  const control = ledgers.data?.find(
    (l) =>
      l.account_group_id === params.group &&
      PARTY_SUBGROUPS.some((s) => s.code === l.code)
  );
  const sub = PARTY_SUBGROUPS.find((s) => s.code === control?.code);
  const title = group?.name ?? control?.group_name ?? "Ledger";

  const fyValue = params.fy || (parties.data?.fy_id ?? "");
  const year = years.data?.find((y) => y.id === fyValue);
  const noYear =
    (years.data && years.data.length === 0) || isNoYear(parties.error);

  const open = (ledger: string) => onChange({ ...params, ledger });

  let body: React.ReactNode;
  if (!activeCompany) body = <NoCompany />;
  else if (noYear)
    body = <NoYear what="yet, so there are no balances to show" />;
  else if (parties.isError || ledgers.isError)
    body = (
      <ErrorPanel
        what="the parties"
        onRetry={() => {
          parties.refetch();
          ledgers.refetch();
        }}
      />
    );
  else if (!parties.data || !ledgers.data) body = <TableSkeleton rows={6} />;
  else if (!control || !sub)
    body = (
      <EmptyPanel icon={TriangleAlert} title="Can't show this group">
        Choose a ledger or a group above.
      </EmptyPanel>
    );
  else {
    const all = parties.data[sub.list];
    const rows = filterParties(all, query);
    body = (
      <>
        <div className="overflow-x-auto">
          <table className="w-full text-[13.5px]" aria-label={title}>
            <thead>
              <tr className={THEAD_ROW}>
                <th className={TH}>Name</th>
                <th className={TH}>GSTIN</th>
                <th className={cn(TH, "text-right")}>Closing balance</th>
              </tr>
            </thead>
            <tbody>
              <tr
                data-row="control"
                onClick={() => open(control.id)}
                className={cn(ROW, "bg-surface-muted")}
              >
                <td className="px-4 py-2.5" colSpan={3}>
                  <button type="button" className={NAME}>
                    {control.name} — entries with no party name
                  </button>
                </td>
              </tr>
              {rows.map((p) => (
                <tr
                  key={p.party_id}
                  data-party={p.party_id}
                  onClick={() => open(p.ledger_id)}
                  className={ROW}
                >
                  <td className="px-4 py-2.5">
                    <button type="button" className={NAME}>
                      {p.name}
                    </button>
                  </td>
                  <td className="px-4 py-2.5 font-mono text-[12.5px] text-muted">
                    {p.gstin || "—"}
                  </td>
                  <td className="px-4 py-2.5 text-right">
                    <span className="inline-flex items-center gap-2">
                      <Net value={p.closing_net} />
                      <PositionPill position={p.position} />
                    </span>
                  </td>
                </tr>
              ))}
              {all.length > 0 && rows.length === 0 && (
                <tr>
                  <td colSpan={3} className="px-4 py-4 text-[13px] text-muted">
                    No {sub.noun} match “{query.trim()}”.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
        {all.length === 0 && (
          <EmptyPanel
            icon={Users}
            title={`No ${sub.noun} yet`}
            action={
              <Link
                href="/masters/parties"
                className="text-[13px] font-medium text-brand hover:underline"
              >
                Add them in Masters → Parties
              </Link>
            }
          />
        )}
      </>
    );
  }

  return (
    <div className="space-y-5">
      <BooksHeader eyebrow="Masters" title={title} aside={picker}>
        {[parent?.name, year?.label].filter(Boolean).join(" · ")}
        {parent || year ? ". " : ""}Pick a party to see its statement.
      </BooksHeader>

      <div className="flex flex-wrap items-end gap-2">
        {years.data && years.data.length > 0 && (
          <FySelect
            years={years.data}
            value={fyValue}
            // statement dates belong to a year
            onChange={(fy) => onChange({ ...params, fy, from: "", to: "" })}
          />
        )}
        <SearchBox
          value={query}
          onChange={setQuery}
          placeholder="Name or GSTIN…"
          label="Search parties"
        />
      </div>

      <Card>{body}</Card>
    </div>
  );
}
