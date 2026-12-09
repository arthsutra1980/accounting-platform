"use client";

import { useSearchParams } from "next/navigation";
import { Suspense } from "react";
import { FilePlus2, Lock } from "lucide-react";

import { EntryBuilder } from "@/components/entry/entry-builder";
import {
  BooksHeader,
  Card,
  EmptyPanel,
  NoCompany,
} from "@/components/books/page-parts";
import { useAuth } from "@/lib/auth/auth-context";
import { useCan } from "@/lib/auth/use-can";
import { useStockEnabled } from "@/lib/stock-queries";

/**
 * `?note=credit_note|debit_note&against=<voucher id>` opens the builder on a
 * note linked to that invoice (voucher detail "Issue credit note" action).
 */
function NewEntryBuilder({ stockOn }: { stockOn: boolean }) {
  const params = useSearchParams();
  const note = params.get("note");
  const initialType =
    note === "credit_note" || note === "debit_note" ? note : "sales";
  return (
    <EntryBuilder
      allowItems={stockOn}
      allowNotes
      initialType={initialType}
      initialAgainstId={initialType === "sales" ? "" : (params.get("against") ?? "")}
    />
  );
}

export default function NewEntryPage() {
  const { activeCompany } = useAuth();
  const canWrite = useCan("vouchers:write");
  const stockOn = useStockEnabled() === true;

  let body: React.ReactNode;
  if (!activeCompany)
    body = (
      <Card>
        <NoCompany />
      </Card>
    );
  else if (!canWrite)
    body = (
      <Card>
        <EmptyPanel icon={Lock} title="Read-only access">
          Your role can view the books but not record entries.
        </EmptyPanel>
      </Card>
    );
  else
    body = (
      <>
        <p className="flex gap-2 rounded-lg border border-border bg-brand-tint px-4 py-3 text-[13px] text-fg">
          <FilePlus2 className="mt-0.5 size-4 shrink-0 text-brand" />
          <span>
            Use <b>⚡ Quick voucher</b> (sidebar) for a fast pop-up when you
            just need to record one entry. This page is the same builder in
            full, with the live double-entry preview beside it. Both save to the
            one vouchers list — nothing is stored twice.
          </span>
        </p>
        <Suspense>
          <NewEntryBuilder stockOn={stockOn} />
        </Suspense>
      </>
    );

  return (
    <div className="space-y-6">
      <BooksHeader title="New entry">
        The full workspace builder — records to{" "}
        <b className="text-fg">{activeCompany?.name ?? "this company"}</b>. The
        engine builds balanced Dr/Cr lines, then posts them to the real ledgers.
      </BooksHeader>
      {body}
    </div>
  );
}
