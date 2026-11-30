/**
 * The document lifecycle stepper (plan 0008, FE2). There is no timeline table:
 * every stage is derived from the document's status, its linked vouchers and
 * its reading.
 */
import type { DocumentVoucher } from "@/lib/api/auth-types";
import type { DocumentDetail } from "@/lib/api/types";

/**
 * ok = done · active = being worked on · hold = needs attention ·
 * stop = ended here · off = not reached
 */
export type StageState = "ok" | "active" | "hold" | "stop" | "off";

export type StageId =
  | "upload"
  | "classify"
  | "ocr"
  | "validate"
  | "masters"
  | "draft"
  | "post"
  | "review"
  | "reporting";

export interface Stage {
  id: StageId;
  title: string;
  state: StageState;
  note: string;
}

const TITLES: [StageId, string][] = [
  ["upload", "Upload"],
  ["classify", "Classify"],
  ["ocr", "OCR extract"],
  ["validate", "Validate"],
  ["masters", "Match masters"],
  ["draft", "Draft voucher"],
  ["post", "Approve & post"],
  ["review", "Review"],
  ["reporting", "Reporting"],
];

type Step = [StageState, string];
type Steps = Partial<Record<StageId, Step>>;

/** Why a failed or duplicate document stopped, from its stored reading. */
export function stopReason(detail: DocumentDetail): string | null {
  return (
    detail.duplicate?.reason ??
    detail.extraction?.invoices
      ?.flatMap((i) => i.exceptions ?? [])
      .find((e) => e.severity === "error")?.message ??
    null
  );
}

const plural = (n: number, word: string) => `${n} ${word}${n === 1 ? "" : "s"}`;

function validateStep(detail: DocumentDetail): Step {
  const issues = (detail.extraction?.invoices ?? [])
    .flatMap((i) => i.exceptions ?? [])
    .filter((e) => e.severity !== "info")
    // errors first, so the one shown is the worst
    .sort((a, b) => Number(b.severity === "error") - Number(a.severity === "error"));
  if (issues.length === 0) return ["ok", "The checks flagged nothing."];
  const more = issues.length > 1 ? ` (+${issues.length - 1} more)` : "";
  // once it is booked, what was flagged no longer holds anything up
  const booked =
    detail.status === "bridged" || detail.status === "partially_bridged";
  return [booked ? "ok" : "hold", `${issues[0].message}${more}`];
}

function mastersStep(detail: DocumentDetail): Step {
  const created = detail.invoices.filter((i) => i.party_is_new);
  if (created.length > 0) {
    const names = [...new Set(created.map((i) => i.party_name))].join(", ");
    return [
      "hold",
      `New party: ${names}. Its ledger is created when the draft is made.`,
    ];
  }
  if (detail.invoices.some((i) => !i.party_name))
    return ["hold", "No party name was read."];
  if (detail.invoices.length === 0)
    return ["hold", "No invoice was read, so there is nothing to match."];
  return ["ok", "Party is already known."];
}

/** What the linked vouchers say about drafting, posting and reporting. */
function voucherSteps(detail: DocumentDetail): Steps {
  const { status, vouchers } = detail;
  const live = vouchers.filter((v) => v.status !== "cancelled");
  const drafts = live.filter((v) => v.status !== "posted");
  const posted = live.filter((v) => v.status === "posted");
  // a reversed voucher stays `posted`
  const inEffect = posted.filter((v) => !v.reversal_voucher_id);
  const reversed = posted.length - inEffect.length;
  const partial = status === "partially_bridged";
  const awaiting = status === "extracted" || status === "reviewed";

  if (live.length === 0) {
    if (vouchers.length > 0)
      return {
        draft: ["stop", "The linked voucher was cancelled."],
        post: ["off", "Nothing posted."],
      };
    if (awaiting)
      return {
        draft: ["off", "Not created yet. It is created on approval."],
        post: ["hold", "Awaiting approval."],
      };
    // bridged, yet the payload links nothing: say so rather than claim a draft
    return { draft: ["hold", "No linked voucher found."] };
  }

  const numbers = posted.map((v) => v.number).filter(Boolean);
  const post: Step =
    drafts.length > 0
      ? ["hold", `${plural(drafts.length, "draft")} waiting to be posted.`]
      : partial
        ? ["hold", "Posted so far, but some invoices have no voucher yet."]
        : reversed > 0
          ? ["hold", `${plural(reversed, "posted voucher")} reversed.`]
          : ["ok", `${numbers.join(", ") || "Voucher"} posted.`];

  const reporting: Step =
    inEffect.length === 0
      ? ["off", "Nothing is in the books."]
      : [
          inEffect.length === live.length && !partial ? "ok" : "hold",
          `${plural(inEffect.length, "posted voucher")} in the ledgers and trial balance.`,
        ];

  return {
    draft: partial
      ? [
          "hold",
          `${plural(live.length, "voucher")} created; some invoices have none yet.`,
        ]
      : ["ok", `${plural(live.length, "voucher")} created.`],
    post,
    reporting,
  };
}

function steps(detail: DocumentDetail): Steps {
  const gstr2a = detail.kind === "gstr2a";
  const base: Steps = {
    upload: ["ok", "File stored."],
    classify: [
      "ok",
      gstr2a ? "Received as a GSTR-2A workbook." : "Received as an invoice.",
    ],
  };
  const read: Step = ["ok", "Fields read from the file."];

  switch (detail.status) {
    case "uploaded":
      return base;
    case "queued":
      return { ...base, ocr: ["active", "Queued for reading."] };
    case "processing":
      return { ...base, ocr: ["active", "Reading the file…"] };
    case "failed":
      return {
        ...base,
        ocr: ["stop", stopReason(detail) ?? "This file couldn't be processed."],
      };
    case "rejected_duplicate": {
      const original = detail.duplicate?.original_filename;
      return {
        ...base,
        ocr: read,
        validate: [
          "stop",
          (stopReason(detail) ?? "This invoice was already uploaded.") +
            (original ? ` Original file: ${original}` : ""),
        ],
        draft: ["off", "Not created."],
        post: ["off", "Nothing posted."],
        review: ["stop", "Rejected as a duplicate."],
      };
    }
    case "extracted":
    case "reviewed":
    case "partially_bridged":
    case "bridged": {
      const common: Steps = { ...base, ocr: read, validate: validateStep(detail) };
      // reconciliation only: the engine never books a GSTR-2A
      if (gstr2a)
        return {
          ...common,
          masters: ["off", "Not used for GSTR-2A."],
          draft: ["off", "GSTR-2A files are not booked."],
        };
      return {
        ...common,
        masters: mastersStep(detail),
        review:
          detail.status === "extracted"
            ? ["off", "Not reviewed yet."]
            : ["ok", "Reviewed reading saved."],
        ...voucherSteps(detail),
      };
    }
    default:
      // a status this build doesn't know: claim nothing past the upload
      return base;
  }
}

/** All nine stages, in order. */
export function deriveLifecycle(detail: DocumentDetail): Stage[] {
  const known = steps(detail);
  return TITLES.map(([id, title]) => {
    const [state, note] = known[id] ?? ["off", "—"];
    return { id, title, state, note };
  });
}

/** What the detail payload is derived from, as far as a list row can tell. */
export const documentVersion = (doc: {
  status: string;
  vouchers: DocumentVoucher[];
  /** a stuck job becomes re-queue-able without changing status */
  stale?: boolean;
}) =>
  [
    doc.stale ? `${doc.status}:stale` : doc.status,
    ...doc.vouchers.map(
      (v) => `${v.id}:${v.status}:${v.reversal_voucher_id ?? ""}`
    ),
  ].join("|");
