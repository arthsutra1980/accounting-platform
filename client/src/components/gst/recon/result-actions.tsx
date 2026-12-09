"use client";

import { useState } from "react";

import { Dialog } from "@/components/settings/parts";
import type { ReconAction, ReconResult } from "@/lib/api";
import {
  ACTION_LABEL,
  availableActions,
  NOTE_REQUIRED,
  OUTCOME_LABEL,
  reconRefusal,
} from "@/lib/gst-recon";
import { useReconAction, useReconRun } from "@/lib/gst-recon-queries";
import { formatDisplayDate } from "@/lib/utils";

const BTN =
  "h-7 rounded-md border border-border bg-surface px-2 text-[12px] font-medium hover:bg-surface-muted disabled:opacity-50";

const gstinOf = (r: ReconResult) => r.portal?.supplier_gstin ?? r.book?.gstin ?? "";

/** The unmatched items of the same GSTIN a result can be linked with (D-C6). */
function useLinkCandidates(runId: string, r: ReconResult, enabled: boolean) {
  const other = r.outcome === "missing_in_books" ? "missing_in_portal" : "missing_in_books";
  const gstin = gstinOf(r);
  const q = useReconRun(runId, { outcome: other, q: gstin, pageSize: 100 }, enabled && !!gstin);
  const items = (q.data?.results.items ?? []).filter(
    (c) => gstinOf(c) === gstin && c.state !== "link" && c.id !== r.id
  );
  return { items, loading: q.isLoading };
}

const describe = (c: ReconResult) =>
  c.outcome === "missing_in_portal"
    ? `${c.book?.number ?? ""} · ${c.book?.invoice_no ?? "no invoice no."} · ${formatDisplayDate(c.book?.date ?? "") || c.book?.date || ""}`
    : `${c.portal?.doc_no ?? "no doc no."} · ${formatDisplayDate(c.portal?.doc_date ?? "") || c.portal?.doc_date || ""}`;

/**
 * Row actions by outcome (D-C6). accept/reject post at once; resolve/ignore ask
 * for a note; link asks for a partner. The dialogs are siblings of the
 * buttons, never nested (stacked-dialogs gotcha, conventions.md).
 */
export function ResultActions({
  runId,
  result,
  onError,
}: {
  runId: string;
  result: ReconResult;
  onError: (message: string | null) => void;
}) {
  const act = useReconAction(runId);
  const [dialog, setDialog] = useState<ReconAction | null>(null);
  const [note, setNote] = useState("");
  const [pick, setPick] = useState("");
  const [inline, setInline] = useState<string | null>(null);
  const candidates = useLinkCandidates(runId, result, dialog === "link");
  const actions = availableActions(result);
  if (actions.length === 0) return null;

  const close = () => {
    setDialog(null);
    setNote("");
    setPick("");
    setInline(null);
  };
  async function run(resultId: string, action: ReconAction, extra: { note?: string; voucher_id?: string } = {}) {
    onError(null);
    setInline(null);
    try {
      await act.mutateAsync({ resultId, input: { action, ...extra } });
      close();
    } catch (err) {
      const msg = reconRefusal(err) ?? "That didn't go through. Please try again.";
      if (dialog) setInline(msg);
      else onError(msg);
    }
  }

  function confirm() {
    if (dialog === "link") {
      const c = candidates.items.find((x) => x.id === pick);
      if (!c) return;
      // the portal row's result carries the link; the book voucher is the partner
      if (result.outcome === "missing_in_books")
        void run(result.id, "link", { voucher_id: c.book?.voucher_id });
      else void run(c.id, "link", { voucher_id: result.book?.voucher_id });
    } else if (dialog) void run(result.id, dialog, { note: note.trim() });
  }

  const noteMissing = !!dialog && NOTE_REQUIRED.includes(dialog) && !note.trim();
  return (
    <>
      <div className="flex flex-wrap gap-1.5" data-actions>
        {actions.map((a) => (
          <button
            key={a}
            type="button"
            data-action={a}
            disabled={act.isPending}
            className={BTN}
            onClick={() =>
              a === "accept" || a === "reject" ? void run(result.id, a) : setDialog(a)
            }
          >
            {ACTION_LABEL[a]}
          </button>
        ))}
      </div>
      {dialog && (
        <Dialog
          title={dialog === "link" ? "Link with an unmatched item" : `${ACTION_LABEL[dialog]} — note required`}
          confirmLabel={dialog === "link" ? "Link" : "Save"}
          onConfirm={confirm}
          onClose={close}
          busy={act.isPending}
          disabled={dialog === "link" ? !pick : noteMissing}
          error={inline}
        >
          {dialog === "link" ? (
            <div className="space-y-2">
              <p className="text-[13px] text-muted">
                {OUTCOME_LABEL[result.outcome]} · {gstinOf(result)}. Pick the{" "}
                {result.outcome === "missing_in_books" ? "book voucher" : "portal document"} it belongs to.
              </p>
              <select
                name="link_candidate"
                aria-label="Unmatched item"
                value={pick}
                onChange={(e) => setPick(e.target.value)}
                className="h-9 w-full rounded-lg border border-border bg-surface px-2.5 text-[13px]"
              >
                <option value="">
                  {candidates.loading ? "Loading…" : candidates.items.length ? "Choose one…" : "Nothing unmatched for this GSTIN"}
                </option>
                {candidates.items.map((c) => (
                  <option key={c.id} value={c.id}>
                    {describe(c)}
                  </option>
                ))}
              </select>
            </div>
          ) : (
            <label className="block text-[13px]">
              <span className="font-semibold">Note</span>
              <textarea
                name="note"
                value={note}
                onChange={(e) => setNote(e.target.value)}
                rows={3}
                className="mt-1 w-full rounded-lg border border-border bg-surface px-3 py-2 text-[13px]"
                placeholder="Why is this fine to close?"
              />
            </label>
          )}
        </Dialog>
      )}
    </>
  );
}
