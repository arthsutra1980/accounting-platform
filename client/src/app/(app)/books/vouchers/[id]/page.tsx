"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import { ArrowLeft, BookOpen } from "lucide-react";

import {
  BooksHeader,
  Card,
  EmptyPanel,
  ErrorPanel,
  NoCompany,
  TableSkeleton,
} from "@/components/books/page-parts";
import {
  BalancedBadge,
  sourceLabel,
  VoucherStatusPill,
} from "@/components/books/pills";
import { PostVoucher } from "@/components/books/post-voucher";
import { VoucherCorrections } from "@/components/books/voucher-corrections";
import {
  ReverseChargeBadge,
  VoucherInvoice,
} from "@/components/books/voucher-invoice";
import { VoucherNotes } from "@/components/books/voucher-notes";
import { VoucherItems } from "@/components/books/voucher-items";
import { VoucherJournal } from "@/components/books/voucher-journal";
import { ApiError, getDocument, type Voucher } from "@/lib/api";
import { useAuth } from "@/lib/auth/auth-context";
import { ledgerMap, voucherTotals } from "@/lib/books";
import { useLedgers, useVoucher, useVoucherTypes } from "@/lib/books-queries";
import { formatDisplayDate } from "@/lib/utils";

export default function VoucherDetailPage() {
  const { id } = useParams<{ id: string }>();
  const { activeCompany } = useAuth();
  const voucher = useVoucher(id);
  const ledgers = useLedgers();
  const types = useVoucherTypes();

  const back = (
    <Link
      href="/books/vouchers"
      className="inline-flex items-center gap-1 text-sm text-muted hover:text-fg"
    >
      <ArrowLeft className="size-4" /> Vouchers
    </Link>
  );

  const failed = voucher.error ?? ledgers.error;
  if (!activeCompany || failed || !voucher.data || !ledgers.data) {
    const missing = failed instanceof ApiError && failed.status === 404;
    return (
      <div className="space-y-4">
        {back}
        <Card>
          {!activeCompany ? (
            <NoCompany />
          ) : missing ? (
            <EmptyPanel icon={BookOpen} title="Voucher not found">
              It doesn&apos;t exist in this company&apos;s books.
            </EmptyPanel>
          ) : failed ? (
            <ErrorPanel
              what="this voucher"
              onRetry={() => {
                voucher.refetch();
                ledgers.refetch();
              }}
            />
          ) : (
            <TableSkeleton />
          )}
        </Card>
      </div>
    );
  }

  const v = voucher.data;
  const voucherType = types.data?.find((t) => t.id === v.voucher_type_id);
  const type = voucherType?.name;

  return (
    <div className="space-y-5">
      {back}
      <BooksHeader
        title={
          <>
            {v.number ?? `Draft ${type?.toLowerCase() ?? ""} voucher`}
            <VoucherStatusPill voucher={v} />
            <ReverseChargeBadge on={v.reverse_charge} />
          </>
        }
        aside={<BalancedBadge balanced={voucherTotals(v).balanced} />}
      >
        {[type, formatDisplayDate(v.date) || v.date, v.narration]
          .filter(Boolean)
          .join(" · ")}
      </BooksHeader>

      <PostVoucher voucher={v} />
      <VoucherCorrections voucher={v} typeCode={voucherType?.code} />

      <Card>
        <VoucherJournal voucher={v} ledgers={ledgerMap(ledgers.data)} />
      </Card>

      <VoucherInvoice voucher={v} typeCode={voucherType?.code} />
      <VoucherNotes voucher={v} typeCode={voucherType?.code} />

      {(v.items?.length ?? 0) > 0 && (
        <section className="space-y-2">
          <h2 className="font-display text-[16px] font-semibold">Items</h2>
          <Card>
            <VoucherItems items={v.items!} />
          </Card>
        </section>
      )}

      <div className="flex flex-wrap items-center justify-between gap-3 text-[13px] text-muted">
        <Source voucher={v} />
        <div className="flex flex-wrap gap-4">
          <RelatedLink id={v.reversal_voucher_id} label="Reversal voucher" />
          <RelatedLink id={v.reverses_voucher_id} label="Reverses voucher" />
          <RelatedLink id={v.cancelled_by_voucher_id} label="Cancelled by" />
          {v.status === "posted" && (
            <Link
              href="/books/trial-balance"
              className="font-medium text-brand hover:underline"
            >
              See the trial balance →
            </Link>
          )}
        </div>
      </div>
    </div>
  );
}

function RelatedLink({ id, label }: { id: string | null; label: string }) {
  if (!id) return null;
  return (
    <Link
      href={`/books/vouchers/${id}`}
      className="font-medium text-brand hover:underline"
    >
      {label} →
    </Link>
  );
}

function Source({ voucher }: { voucher: Voucher }) {
  const documentId = voucher.source_document_id;
  // the file name is a nicety: without it the source still reads correctly
  const document = useQuery({
    queryKey: ["documents", "detail", documentId],
    queryFn: () => getDocument(documentId!),
    enabled: !!documentId,
  });
  return (
    <p>
      Source: <b className="text-fg">{sourceLabel(voucher.source)}</b>
      {document.data && ` from ${document.data.filename}`}
    </p>
  );
}
