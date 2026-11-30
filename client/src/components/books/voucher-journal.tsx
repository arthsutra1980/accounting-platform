import { Amount } from "@/components/books/amount";
import type { Ledger, Voucher } from "@/lib/api/types";
import { voucherTotals } from "@/lib/books";

/** One voucher's double-entry lines, with ledger ids resolved to names. */
export function VoucherJournal({
  voucher,
  ledgers,
}: {
  voucher: Voucher;
  ledgers: Map<string, Ledger>;
}) {
  const totals = voucherTotals(voucher);
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-[13.5px]">
        <thead>
          <tr className="border-b border-border text-left text-[12px] uppercase tracking-wide text-muted-2">
            <th className="px-4 py-3 font-semibold">Ledger</th>
            <th className="px-4 py-3 text-right font-semibold text-dr">
              Debit (Dr)
            </th>
            <th className="px-4 py-3 text-right font-semibold text-cr">
              Credit (Cr)
            </th>
          </tr>
        </thead>
        <tbody>
          {[...voucher.lines]
            .sort((a, b) => a.line_no - b.line_no)
            .map((line) => (
              <tr key={line.id} className="border-b border-line-soft">
                <td className="px-4 py-2.5">
                  <span className="text-fg">
                    {ledgers.get(line.ledger_id)?.name ?? "Unknown ledger"}
                  </span>
                  {line.narration && (
                    <span className="block text-[12px] text-muted">
                      {line.narration}
                    </span>
                  )}
                </td>
                <td className="px-4 py-2.5 text-right">
                  <Amount value={line.debit} side="dr" />
                </td>
                <td className="px-4 py-2.5 text-right">
                  <Amount value={line.credit} side="cr" />
                </td>
              </tr>
            ))}
        </tbody>
        <tfoot>
          <tr className="border-t-2 border-border font-semibold">
            <td className="px-4 py-3.5">Total</td>
            <td className="px-4 py-3.5 text-right">
              <Amount value={totals.debit} side="dr" />
            </td>
            <td className="px-4 py-3.5 text-right">
              <Amount value={totals.credit} side="cr" />
            </td>
          </tr>
        </tfoot>
      </table>
    </div>
  );
}
