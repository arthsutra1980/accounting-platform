"use client";

import { useState } from "react";
import { Loader2, Undo2, XCircle } from "lucide-react";

import { Field, FIELD } from "@/components/entry/fields";
import { Button } from "@/components/ui/button";
import type { Voucher } from "@/lib/api/types";
import { useCan } from "@/lib/auth/use-can";
import { useCorrectVoucher } from "@/lib/books-queries";
import { todayIso } from "@/lib/utils";

type Mode = "cancel" | "reverse" | null;

/** Opening balances are managed in Settings and by FY close, not here. */
const OPENING_CODE = "OPENING_BALANCE";

/**
 * Plan 0013 D3: whether a voucher can be cancelled or reversed from its page.
 * The server still decides; this only hides buttons that would be refused.
 */
export function canCorrect(
  voucher: Pick<
    Voucher,
    "status" | "reversal_voucher_id" | "cancelled_by_voucher_id"
  >,
  typeCode: string | undefined,
): boolean {
  return (
    voucher.status === "posted" &&
    !voucher.reversal_voucher_id &&
    !voucher.cancelled_by_voucher_id &&
    typeCode !== undefined &&
    typeCode !== OPENING_CODE
  );
}

/** Cancel (same-date contra) or reverse (dated reversal) a posted voucher. */
export function VoucherCorrections({
  voucher,
  typeCode,
}: {
  voucher: Voucher;
  typeCode: string | undefined;
}) {
  const allowed = useCan("vouchers:post");
  const correct = useCorrectVoucher();
  const [mode, setMode] = useState<Mode>(null);
  const [reason, setReason] = useState("");
  const [date, setDate] = useState(todayIso());
  const [error, setError] = useState<string | null>(null);

  if (!allowed || !canCorrect(voucher, typeCode)) return null;

  function open(next: Mode) {
    setMode(next);
    setReason("");
    setDate(todayIso());
    setError(null);
  }

  function submit(e: React.FormEvent) {
    e.preventDefault();
    if (!reason.trim())
      return setError("Give a reason — it is kept in the audit log.");
    if (mode === "reverse" && !date) return setError("Pick the reversal date.");
    setError(null);
    const input =
      mode === "cancel"
        ? { kind: "cancel" as const, id: voucher.id, reason: reason.trim() }
        : {
            kind: "reverse" as const,
            id: voucher.id,
            reason: reason.trim(),
            reversal_date: date,
          };
    correct.mutate(input, {
      onSuccess: (o) =>
        o.kind === "refused" ? setError(o.message) : setMode(null),
    });
  }

  if (!mode)
    return (
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-[var(--radius)] border border-border px-4 py-3">
        <p className="max-w-[60ch] text-[13px] text-muted">
          Posted vouchers can&apos;t be edited. Cancel it, or reverse it on a
          later date — either way a contra voucher is posted and both stay in
          the books.
        </p>
        <div className="flex items-center gap-2">
          <Button size="sm" variant="outline" onClick={() => open("reverse")}>
            <Undo2 className="size-4" /> Reverse
          </Button>
          <Button size="sm" variant="danger" onClick={() => open("cancel")}>
            <XCircle className="size-4" /> Cancel voucher
          </Button>
        </div>
      </div>
    );

  return (
    <form
      onSubmit={submit}
      aria-label={mode === "cancel" ? "Cancel voucher" : "Reverse voucher"}
      className="space-y-3 rounded-[var(--radius)] border border-border bg-surface-muted px-4 py-3"
    >
      <p className="text-[13px] text-fg">
        {mode === "cancel"
          ? `Cancel ${voucher.number ?? "this voucher"}? A contra voucher dated ${voucher.date} undoes it.`
          : `Reverse ${voucher.number ?? "this voucher"}? A contra voucher on the date below undoes it from then on.`}
      </p>
      <div className="grid gap-3 sm:grid-cols-[1fr_180px]">
        <Field label="Reason (kept in the audit log)">
          <input
            name="correctionReason"
            value={reason}
            autoFocus
            maxLength={500}
            onChange={(e) => setReason(e.target.value)}
            className={FIELD}
          />
        </Field>
        {mode === "reverse" && (
          <Field label="Reversal date">
            <input
              name="reversalDate"
              type="date"
              value={date}
              min={voucher.date}
              onChange={(e) => setDate(e.target.value)}
              className={FIELD}
            />
          </Field>
        )}
      </div>
      {error && (
        <p role="alert" className="text-[13px] text-danger-fg">
          {error}
        </p>
      )}
      <div className="flex justify-end gap-2">
        <Button
          type="button"
          size="sm"
          variant="outline"
          disabled={correct.isPending}
          onClick={() => setMode(null)}
        >
          Back
        </Button>
        <Button
          type="submit"
          size="sm"
          variant={mode === "cancel" ? "danger" : "primary"}
          disabled={correct.isPending}
        >
          {correct.isPending && <Loader2 className="size-4 animate-spin" />}
          {mode === "cancel" ? "Confirm cancel" : "Confirm reverse"}
        </Button>
      </div>
    </form>
  );
}
