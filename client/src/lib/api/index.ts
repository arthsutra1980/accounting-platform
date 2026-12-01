import { apiDownload, apiFetch, apiPost, apiUpload } from "./client";
import type {
  AccountGroup,
  BridgeItem,
  CancelVoucherInput,
  Client,
  ClientList,
  CompanyConfig,
  CompanyPatch,
  CompanyView,
  CreatedFinancialYear,
  CreateLedgerInput,
  DocumentDetail,
  EntryIntent,
  EntryPreview,
  ExportKind,
  FinancialPeriod,
  FinancialYear,
  FinancialYearInput,
  Invoice,
  Ledger,
  LedgerView,
  OpeningBalances,
  OpeningBalancesInput,
  ReconSummary,
  ReverseVoucherInput,
  ReviewedInvoice,
  TrialBalance,
  UploadResult,
  UploadedDocument,
  Voucher,
  VoucherStatus,
  VoucherType,
} from "./types";

export * from "./types";
export { ApiError } from "./errors";

// ——— active company (plan 0010 K1/K2) ————————————————————————————————
export const getCompany = () => apiFetch<CompanyView>("/api/v1/company");
/** K2 — 409 (GSTIN taken, state change after posting) / 422 shown inline. */
export const updateCompany = (patch: CompanyPatch) =>
  apiFetch<{ company: CompanyView["company"] }>(
    "/api/v1/company",
    {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(patch),
    },
    [409, 422]
  ).then((r) => r.company);

// ——— stored clients (the one persisted surface) ——————————————————————
export const listClients = (q = "") =>
  apiFetch<ClientList>(`/api/v1/clients?q=${encodeURIComponent(q)}`);
export const createClient = (c: CompanyConfig, activate = true) =>
  apiPost<Client>(`/api/v1/clients?activate=${activate}`, c);
export const updateClient = (id: number, c: CompanyConfig) =>
  apiFetch<Client>(`/api/v1/clients/${id}`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(c),
  });
export const activateClient = (id: number) =>
  apiPost<Client>(`/api/v1/clients/${id}/activate`, {});
export const deleteClient = (id: number) =>
  apiFetch<{ deleted: number; active_id: number | null }>(
    `/api/v1/clients/${id}`,
    { method: "DELETE" }
  );

// ——— extraction / import / recompute / reconcile ————————————————————
export const extract = (files: File[]) =>
  apiUpload<UploadResult>("/api/v1/extract", files);
export const importGstr2a = (files: File[]) =>
  apiUpload<UploadResult>("/api/v1/import/gstr2a", files);
export const recompute = (invoices: Invoice[]) =>
  apiPost<Invoice[]>("/api/v1/recompute", { invoices });
export const reconcile = (invoices: Invoice[]) =>
  apiPost<ReconSummary>("/api/v1/reconcile", { invoices });

// ——— stored documents → books ———————————————————————————————————————
const id_ = encodeURIComponent;

export const getDocument = (id: string) =>
  apiFetch<DocumentDetail>(`/api/v1/documents/${id_(id)}`);
/**
 * Refusals the inbox maps to its own message (`saveFailure`, `actionFailure`,
 * `bridgeWithReview`, `postWithReason`): a normal answer, so not logged as
 * errors.
 */
const SAVE_REFUSALS = [409, 422]; // duplicate / not reviewable · identity_required
const ACTION_REFUSALS = [404, 409]; // gone · still_processing / wrong status
const BRIDGE_REFUSALS = [409, 413, 422];

/** One entry per stored invoice, in stored order. */
export const putExtraction = (id: string, invoices: ReviewedInvoice[]) =>
  apiFetch<DocumentDetail>(
    `/api/v1/documents/${id_(id)}/extraction`,
    {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ invoices }),
    },
    SAVE_REFUSALS
  );
/** Soft discard (204): the row and the stored file are kept for audit. */
export const discardDocument = (id: string) =>
  apiFetch<void>(
    `/api/v1/documents/${id_(id)}`,
    { method: "DELETE" },
    ACTION_REFUSALS
  );
/** Read a failed / rejected document again (202, back to `queued`). */
export const requeueDocument = (id: string) =>
  apiPost<UploadedDocument>(
    `/api/v1/documents/${id_(id)}/requeue`,
    {},
    ACTION_REFUSALS
  );
export const bridgeDocument = (id: string) =>
  apiPost<{ items: BridgeItem[] }>(
    `/api/v1/documents/${id_(id)}/bridge`,
    {},
    BRIDGE_REFUSALS
  ).then((r) => r.items);

// ——— vouchers ———————————————————————————————————————————————————————
type OneVoucher = { voucher: Voucher };
const unwrapVoucher = (r: OneVoucher) => r.voucher;

export const listVouchers = (status?: VoucherStatus) =>
  apiFetch<{ vouchers: Voucher[] }>(
    status ? `/api/v1/vouchers?status=${id_(status)}` : "/api/v1/vouchers"
  ).then((r) => r.vouchers);
export const getVoucher = (id: string) =>
  apiFetch<OneVoucher>(`/api/v1/vouchers/${id_(id)}`).then(unwrapVoucher);
/** 409/422 (locked period, unbalanced…) are explained by `postWithReason`. */
export const postVoucher = (id: string) =>
  apiPost<OneVoucher>(`/api/v1/vouchers/${id_(id)}/post`, {}, [409, 422]).then(
    unwrapVoucher
  );
export const cancelVoucher = (id: string, input: CancelVoucherInput) =>
  apiPost<OneVoucher>(`/api/v1/vouchers/${id_(id)}/cancel`, input).then(
    unwrapVoucher
  );
export const reverseVoucher = (id: string, input: ReverseVoucherInput) =>
  apiPost<OneVoucher>(`/api/v1/vouchers/${id_(id)}/reverse`, input).then(
    unwrapVoucher
  );

// ——— masters + reports ——————————————————————————————————————————————
export const listLedgers = () =>
  apiFetch<{ ledgers: Ledger[] }>("/api/v1/ledgers").then((r) => r.ledgers);
/** C2 */
export const listAccountGroups = () =>
  apiFetch<{ account_groups: AccountGroup[] }>("/api/v1/account-groups").then(
    (r) => r.account_groups
  );
/** C3 — 409 (name taken) / 422 (bad name, gstin, state…) are shown inline. */
export const createLedger = (input: CreateLedgerInput) =>
  apiPost<{ ledger: Ledger }>("/api/v1/ledgers", input, [409, 422]).then(
    (r) => r.ledger
  );

// ——— manual entry (plan 0009, ADR-0027) ————————————————————————————
/** Refusals the builder explains inline (`entryFailure`): a normal answer. */
const ENTRY_REFUSALS = [404, 422];
/** C4 — the server composes the lines; writes nothing. */
export const previewEntry = (intent: EntryIntent) =>
  apiPost<{ preview: EntryPreview }>(
    "/api/v1/entries/preview",
    intent,
    ENTRY_REFUSALS
  ).then((r) => r.preview);
/** C5 — creates a draft only; posting is `postVoucher`. */
export const createEntry = (intent: EntryIntent) =>
  apiPost<OneVoucher>("/api/v1/entries", intent, ENTRY_REFUSALS).then(
    unwrapVoucher
  );
export const listVoucherTypes = () =>
  apiFetch<{ voucher_types: VoucherType[] }>("/api/v1/voucher-types").then(
    (r) => r.voucher_types
  );
export const getTrialBalance = (fyId: string) =>
  apiFetch<{ trial_balance: TrialBalance }>(
    `/api/v1/trial-balance?fy_id=${id_(fyId)}`
  ).then((r) => r.trial_balance);
export const getLedgerEntries = (ledgerId: string, fyId?: string) =>
  apiFetch<{ ledger: LedgerView }>(
    `/api/v1/ledgers/${id_(ledgerId)}/entries${
      fyId ? `?fy_id=${id_(fyId)}` : ""
    }`
  ).then((r) => r.ledger);

/** K4 */
export const listFinancialYears = () =>
  apiFetch<{ financial_years: FinancialYear[] }>(
    "/api/v1/financial-years"
  ).then((r) => r.financial_years);
/** K5: creates the year + its months, and seeds the chart of accounts if needed. */
export const createFinancialYear = (input: FinancialYearInput) =>
  apiPost<{ financial_year: CreatedFinancialYear }>(
    "/api/v1/financial-years",
    input,
    [409, 422]
  ).then((r) => r.financial_year);

/** Period/FY refusals (already locked, not the next year…) are shown inline. */
const PERIOD_REFUSALS = [404, 409, 422];
const fyPath = (fyId: string) => `/api/v1/financial-years/${id_(fyId)}`;

/** K6 */
export const listPeriods = (fyId: string) =>
  apiFetch<{ periods: FinancialPeriod[] }>(`${fyPath(fyId)}/periods`).then(
    (r) => r.periods
  );
/** Returns the bare period dict (no dates/label) — refetch K6 for those. */
export const lockPeriod = (fyId: string, month: number, reason?: string) =>
  apiPost<{ period: Pick<FinancialPeriod, "id" | "fy_id" | "month" | "status"> }>(
    `${fyPath(fyId)}/periods/${month}/lock`,
    reason ? { reason } : {},
    PERIOD_REFUSALS
  ).then((r) => r.period);
export const unlockPeriod = (fyId: string, month: number, reason?: string) =>
  apiPost<{ period: Pick<FinancialPeriod, "id" | "fy_id" | "month" | "status"> }>(
    `${fyPath(fyId)}/periods/${month}/unlock`,
    reason ? { reason } : {},
    PERIOD_REFUSALS
  ).then((r) => r.period);
/** Close `fyId` and carry its balances into `newFyId` (the next year). */
export const closeFinancialYear = (fyId: string, newFyId: string) =>
  apiPost<{ opening_voucher: Voucher | null }>(
    `${fyPath(fyId)}/close`,
    { new_fy_id: newFyId },
    PERIOD_REFUSALS
  ).then((r) => r.opening_voucher);
/** Final, irreversible lock of a closed year (`fy:finalize`). */
export const lockFinancialYear = (
  fyId: string,
  input: { confirm_label: string; reason: string }
) =>
  apiPost<{ financial_year: CreatedFinancialYear }>(
    `${fyPath(fyId)}/lock`,
    input,
    PERIOD_REFUSALS
  ).then((r) => r.financial_year);

/** K7 */
export const getOpeningBalances = (fyId: string) =>
  apiFetch<{ opening: OpeningBalances }>(
    `${fyPath(fyId)}/opening-balances`
  ).then((r) => r.opening);
/** K8 — the full desired set; 409 (not editable) / 422 shown inline. */
export const setOpeningBalances = (fyId: string, input: OpeningBalancesInput) =>
  apiFetch<{ opening: OpeningBalances }>(
    `${fyPath(fyId)}/opening-balances`,
    {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(input),
    },
    [409, 422]
  ).then((r) => r.opening);

// ——— exports ————————————————————————————————————————————————————————
export async function downloadExport(kind: ExportKind, invoices: Invoice[]) {
  const { blob, filename } = await apiDownload(`/api/v1/export/${kind}`, {
    invoices,
  });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}
