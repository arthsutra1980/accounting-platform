import type { NoteBalance } from "@/lib/api/types";
import { money } from "@/lib/money";
import { formatGstRate, formatQty } from "@/lib/stock";

/**
 * Plan 0018 B-C6 `note_balance`: what is still creditable (sales) or debitable
 * (purchase) on an invoice, per GST rate and per item, exactly as the server
 * sent it — nothing is added or subtracted here.
 */
export function NoteBalanceView({
  balance,
  verb,
  against,
}: {
  balance: NoteBalance;
  /** "creditable" for a sale, "debitable" for a purchase */
  verb: "creditable" | "debitable";
  /** the original's number, for the heading */
  against?: string | null;
}) {
  const nothing = balance.by_rate.length === 0 && balance.items.length === 0;
  return (
    <div data-note-balance className="space-y-1.5 rounded-lg bg-surface-muted p-3">
      <p className="text-[12.5px] font-medium text-fg">
        Still {verb}
        {against ? ` on ${against}` : ""}
      </p>
      {nothing ? (
        <p className="text-[12.5px] text-muted">Nothing left.</p>
      ) : (
        <>
          {balance.by_rate.length > 0 && (
            <table className="w-full text-[12.5px]" aria-label="Remaining by rate">
              <thead>
                <tr className="text-left text-[11px] uppercase tracking-wide text-muted-2">
                  <th className="py-1 pr-2 font-semibold">Rate</th>
                  <th className="py-1 pr-2 text-right font-semibold">Taxable</th>
                  <th className="py-1 pr-2 text-right font-semibold">IGST</th>
                  <th className="py-1 pr-2 text-right font-semibold">CGST</th>
                  <th className="py-1 text-right font-semibold">SGST</th>
                </tr>
              </thead>
              <tbody>
                {balance.by_rate.map((r) => (
                  <tr key={r.gst_rate} data-balance-rate={r.gst_rate}>
                    <td className="py-1 pr-2">{formatGstRate(r.gst_rate)}</td>
                    <td className="py-1 pr-2 text-right tabular">
                      {money(r.taxable).formatted}
                    </td>
                    <td className="py-1 pr-2 text-right tabular">
                      {money(r.igst).formatted}
                    </td>
                    <td className="py-1 pr-2 text-right tabular">
                      {money(r.cgst).formatted}
                    </td>
                    <td className="py-1 text-right tabular">
                      {money(r.sgst).formatted}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          {balance.items.length > 0 && (
            <ul className="text-[12.5px] text-muted" aria-label="Remaining items">
              {balance.items.map((i) => (
                <li key={i.stock_item_id} data-balance-item={i.stock_item_id}>
                  {i.name}: <span className="tabular text-fg">{formatQty(i.qty)}</span>
                </li>
              ))}
            </ul>
          )}
        </>
      )}
    </div>
  );
}
