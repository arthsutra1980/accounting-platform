"use client";

import { useState } from "react";
import {
  CalendarPlus,
  ChevronDown,
  ChevronRight,
  Lock,
  LockOpen,
  ShieldCheck,
} from "lucide-react";

import { ErrorPanel, TableSkeleton } from "@/components/books/page-parts";
import { Field, FIELD } from "@/components/entry/fields";
import { Button } from "@/components/ui/button";
import type {
  FyCloseStock,
  FinancialPeriod,
  FinancialYear,
  FinancialYearInput,
} from "@/lib/api/types";
import { useCan } from "@/lib/auth/use-can";
import { indianFinancialYear, nextFinancialYear } from "@/lib/books";
import {
  useCloseYear,
  useCompany,
  useFinalLockYear,
  useFinancialYears,
  usePeriodLock,
  usePeriods,
  useSetUpYear,
} from "@/lib/books-queries";
import { money } from "@/lib/money";
import { formatQty } from "@/lib/stock";
import { cn, formatDisplayDate, todayIso } from "@/lib/utils";

import { Dialog, Notice, Panel } from "./parts";

const PILL =
  "inline-flex items-center rounded-full px-2 py-0.5 text-[11.5px] font-medium capitalize";
const FY_STATUS: Record<string, string> = {
  open: "bg-success-bg text-success-fg",
  closed: "bg-warning-bg text-warning-fg",
  locked: "bg-surface-muted text-muted",
};

const showDate = (iso: string) => formatDisplayDate(iso) || iso;

/** Oldest first, as a ledger reads. */
const byStart = (years: FinancialYear[]) =>
  [...years].sort((a, b) => a.start_date.localeCompare(b.start_date));

/** The year that follows `fy` (the next start after its end), if any. */
const nextOf = (fy: FinancialYear, years: FinancialYear[]) =>
  byStart(years).find((y) => y.start_date > fy.end_date) ?? null;

export function YearsTab() {
  const company = useCompany();
  const years = useFinancialYears();
  const canManage = useCan("periods:manage");
  const canFinalize = useCan("fy:finalize");
  const [creating, setCreating] = useState<FinancialYearInput | null>(null);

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

  const list = byStart(years.data);
  const latest = list.at(-1);
  const createDialog = creating && (
    <YearDialog
      initial={creating}
      title={list.length ? "Create next year" : "Set up books"}
      onClose={() => setCreating(null)}
    />
  );

  if (!company.data.books.ready || list.length === 0)
    return (
      <Panel title="Set up books" className="max-w-2xl">
        <p className="mb-3 text-[13.5px] text-muted">
          This company has no financial year yet, so nothing can be recorded.
          Setting up the books creates the year, its 12 months and the chart of
          accounts.
        </p>
        {canManage ? (
          <Button onClick={() => setCreating(indianFinancialYear(todayIso()))}>
            <CalendarPlus className="size-4" /> Set up books
          </Button>
        ) : (
          <Notice>Ask your admin to set up the books.</Notice>
        )}
        {createDialog}
      </Panel>
    );

  return (
    <div className="space-y-4">
      <Panel
        title="Financial years"
        aside={
          canManage && latest ? (
            <Button
              size="sm"
              variant="outline"
              onClick={() => setCreating(nextFinancialYear(latest.end_date))}
            >
              <CalendarPlus className="size-4" /> Create next year
            </Button>
          ) : null
        }
      >
        <ul className="divide-y divide-line-soft">
          {list.map((fy) => (
            <YearRow
              key={fy.id}
              fy={fy}
              next={nextOf(fy, list)}
              canManage={canManage}
              canFinalize={canFinalize}
            />
          ))}
        </ul>
      </Panel>
      {createDialog}
    </div>
  );
}

/** K5 with suggested dates (editable); the server checks contiguity. */
function YearDialog({
  initial,
  title,
  onClose,
}: {
  initial: FinancialYearInput;
  title: string;
  onClose: () => void;
}) {
  const create = useSetUpYear();
  const [input, setInput] = useState(initial);
  const [error, setError] = useState<string | null>(null);
  const set = (patch: Partial<FinancialYearInput>) =>
    setInput((i) => ({ ...i, ...patch }));
  return (
    <Dialog
      title={title}
      confirmLabel="Create year"
      busy={create.isPending}
      disabled={!input.label.trim() || !input.start_date || !input.end_date}
      error={error}
      onClose={onClose}
      onConfirm={() =>
        create.mutate(
          { ...input, label: input.label.trim() },
          {
            onSuccess: (o) =>
              o.kind === "refused" ? setError(o.message) : onClose(),
          }
        )
      }
    >
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="Label" className="sm:col-span-2">
          <input
            name="fyLabel"
            value={input.label}
            onChange={(e) => set({ label: e.target.value })}
            className={FIELD}
          />
        </Field>
        <Field label="Starts">
          <input
            type="date"
            name="fyStart"
            value={input.start_date}
            onChange={(e) => set({ start_date: e.target.value })}
            className={FIELD}
          />
        </Field>
        <Field label="Ends">
          <input
            type="date"
            name="fyEnd"
            value={input.end_date}
            onChange={(e) => set({ end_date: e.target.value })}
            className={FIELD}
          />
        </Field>
      </div>
      <p className="text-[12.5px] text-muted">
        Creates the year with 12 open months.
      </p>
    </Dialog>
  );
}

function YearRow({
  fy,
  next,
  canManage,
  canFinalize,
}: {
  fy: FinancialYear;
  next: FinancialYear | null;
  canManage: boolean;
  canFinalize: boolean;
}) {
  const [open, setOpen] = useState(false);
  const [dialog, setDialog] = useState<"close" | "lock" | null>(null);
  const canClose = canManage && fy.status === "open";
  const canLock = canFinalize && fy.status === "closed";

  return (
    <li className="py-2.5" data-fy={fy.id}>
      <div className="flex flex-wrap items-center gap-2">
        <button
          type="button"
          onClick={() => setOpen((o) => !o)}
          aria-expanded={open}
          className="flex min-w-0 flex-1 items-center gap-2 text-left"
        >
          {open ? (
            <ChevronDown className="size-4 text-muted" />
          ) : (
            <ChevronRight className="size-4 text-muted" />
          )}
          <span className="font-semibold">{fy.label}</span>
          <span className="text-[12.5px] text-muted">
            {showDate(fy.start_date)} – {showDate(fy.end_date)}
          </span>
          <span className={cn(PILL, FY_STATUS[fy.status])}>{fy.status}</span>
          {fy.is_earliest && (
            <span className={cn(PILL, "bg-brand-subtle text-brand-subtle-fg")}>
              earliest
            </span>
          )}
        </button>
        {canClose && (
          <Button
            size="sm"
            variant="outline"
            onClick={() => setDialog("close")}
          >
            Close year
          </Button>
        )}
        {canLock && (
          <Button size="sm" variant="outline" onClick={() => setDialog("lock")}>
            <ShieldCheck className="size-4" /> Final lock
          </Button>
        )}
      </div>
      {open && (
        <PeriodGrid fy={fy} canManage={canManage && fy.status !== "locked"} />
      )}
      {dialog === "close" && (
        <CloseDialog fy={fy} next={next} onClose={() => setDialog(null)} />
      )}
      {dialog === "lock" && (
        <FinalLockDialog fy={fy} onClose={() => setDialog(null)} />
      )}
    </li>
  );
}

function PeriodGrid({
  fy,
  canManage,
}: {
  fy: FinancialYear;
  canManage: boolean;
}) {
  const periods = usePeriods(fy.id);
  const [acting, setActing] = useState<FinancialPeriod | null>(null);

  if (periods.isError)
    return <ErrorPanel what="the months" onRetry={() => periods.refetch()} />;
  if (!periods.data) return <TableSkeleton rows={2} />;
  return (
    <>
      <div className="mt-2 grid grid-cols-2 gap-2 pl-6 sm:grid-cols-3 lg:grid-cols-4">
        {periods.data.map((p) => (
          <div
            key={p.id}
            data-month={p.month}
            className={cn(
              "flex items-center justify-between gap-2 rounded-lg border px-2.5 py-1.5 text-[13px]",
              p.status === "locked"
                ? "border-border bg-surface-muted text-muted"
                : "border-border bg-surface"
            )}
          >
            <span className="flex items-center gap-1.5">
              {p.status === "locked" ? (
                <Lock className="size-3.5" />
              ) : (
                <LockOpen className="size-3.5 text-success-fg" />
              )}
              {p.label}
            </span>
            {canManage && (
              <button
                type="button"
                onClick={() => setActing(p)}
                className="text-[12px] font-medium text-brand hover:underline"
              >
                {p.status === "locked" ? "Unlock" : "Lock"}
              </button>
            )}
          </div>
        ))}
      </div>
      {acting && (
        <PeriodDialog fy={fy} period={acting} onClose={() => setActing(null)} />
      )}
    </>
  );
}

function PeriodDialog({
  fy,
  period,
  onClose,
}: {
  fy: FinancialYear;
  period: FinancialPeriod;
  onClose: () => void;
}) {
  const action = usePeriodLock();
  const lock = period.status !== "locked";
  const [reason, setReason] = useState("");
  const [error, setError] = useState<string | null>(null);
  return (
    <Dialog
      title={`${lock ? "Lock" : "Unlock"} ${period.label}`}
      confirmLabel={lock ? "Lock month" : "Unlock month"}
      busy={action.isPending}
      error={error}
      onClose={onClose}
      onConfirm={() =>
        action.mutate(
          {
            fyId: fy.id,
            month: period.month,
            lock,
            reason: reason.trim() || undefined,
          },
          {
            onSuccess: (o) =>
              o.kind === "refused" ? setError(o.message) : onClose(),
          }
        )
      }
    >
      <p className="text-[13px] text-muted">
        {lock
          ? "Nothing can be posted into a locked month until it is unlocked."
          : "Posting into this month will be allowed again."}
      </p>
      <Field label="Reason (optional, kept in the audit log)">
        <input
          name="periodReason"
          value={reason}
          onChange={(e) => setReason(e.target.value)}
          className={FIELD}
        />
      </Field>
    </Dialog>
  );
}

function CloseDialog({
  fy,
  next,
  onClose,
}: {
  fy: FinancialYear;
  next: FinancialYear | null;
  onClose: () => void;
}) {
  const close = useCloseYear();
  const [error, setError] = useState<string | null>(null);
  const [carried, setCarried] = useState<FyCloseStock | null>(null);
  if (carried)
    return (
      <Dialog
        title={`${fy.label} closed`}
        confirmLabel="Done"
        hideCancel
        onClose={onClose}
        onConfirm={onClose}
      >
        <CarriedStock stock={carried} into={next?.label ?? "the next year"} />
      </Dialog>
    );
  return (
    <Dialog
      title={`Close ${fy.label}`}
      confirmLabel="Close year"
      busy={close.isPending}
      disabled={!next}
      error={error}
      onClose={onClose}
      onConfirm={() =>
        next &&
        close.mutate(
          { fyId: fy.id, newFyId: next.id },
          {
            onSuccess: (o) => {
              if (o.kind === "refused") return setError(o.message);
              // S8: show what stock was carried before closing the dialog
              if (o.value.stock) return setCarried(o.value.stock);
              onClose();
            },
          }
        )
      }
    >
      {next ? (
        <p className="text-[13px] text-muted">
          Locks all 12 months of {fy.label} and carries its balance-sheet
          balances into <b className="text-fg">{next.label}</b> as opening
          balances (profit or loss goes to retained earnings).
        </p>
      ) : (
        <Notice tone="warn">
          Create the next year first — closing carries the balances into it.
        </Notice>
      )}
    </Dialog>
  );
}

/** S8 close `stock`: the server's carried value, adjustment and leftovers. */
export function CarriedStock({ stock, into }: { stock: FyCloseStock; into: string }) {
  const adj = money(stock.retained_earnings_adjustment);
  const credit = !adj.isZero && !adj.formatted.startsWith("-");
  return (
    <div className="space-y-2 text-[13px]" data-carried-stock>
      <p>
        Closing stock carried into <b>{into}</b> as Stock-in-Hand opening:{" "}
        <b className="tabular">{money(stock.carried_value).formatted}</b>.
      </p>
      {!adj.isZero && (
        <p className="text-muted">
          Retained Earnings {credit ? "credited" : "debited"} with{" "}
          <span className="tabular text-fg">
            {adj.formatted.replace(/^-/, "")}
          </span>{" "}
          (closing stock − opening stock).
        </p>
      )}
      {stock.not_carried.length > 0 && (
        <Notice tone="warn">
          Not carried (below zero at year end):{" "}
          {stock.not_carried
            .map((i) => `${i.name} (${formatQty(i.close_qty)})`)
            .join(", ")}
          .
        </Notice>
      )}
    </div>
  );
}

function FinalLockDialog({
  fy,
  onClose,
}: {
  fy: FinancialYear;
  onClose: () => void;
}) {
  const lock = useFinalLockYear();
  const [label, setLabel] = useState("");
  const [reason, setReason] = useState("");
  const [error, setError] = useState<string | null>(null);
  return (
    <Dialog
      title={`Final lock ${fy.label}`}
      confirmLabel="Lock for good"
      confirmTone="danger"
      busy={lock.isPending}
      disabled={label !== fy.label || !reason.trim()}
      error={error}
      onClose={onClose}
      onConfirm={() =>
        lock.mutate(
          { fyId: fy.id, confirm_label: label, reason: reason.trim() },
          {
            onSuccess: (o) =>
              o.kind === "refused" ? setError(o.message) : onClose(),
          }
        )
      }
    >
      <Notice tone="warn">
        This cannot be undone: the months can never be unlocked and the
        carried-forward opening can no longer be regenerated.
      </Notice>
      <Field label={`Type ${fy.label} to confirm`}>
        <input
          name="confirmLabel"
          value={label}
          onChange={(e) => setLabel(e.target.value)}
          className={FIELD}
        />
      </Field>
      <Field label="Reason (kept in the audit log)">
        <input
          name="lockReason"
          value={reason}
          onChange={(e) => setReason(e.target.value)}
          className={FIELD}
        />
      </Field>
    </Dialog>
  );
}
