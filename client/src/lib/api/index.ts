import { apiDownload, apiFetch, apiPost, apiUpload } from "./client";

export * from "./gst";
export * from "./gst-recon";
import type {
  AccountGroup,
  AccountGroupInput,
  AccountGroupPatch,
  BalanceSheet,
  BridgeItem,
  CancelVoucherInput,
  ChartOfAccounts,
  Client,
  ClientList,
  CompanyConfig,
  CompanyPatch,
  CompanyView,
  CreatedFinancialYear,
  CreateLedgerInput,
  DayBook,
  DocumentDetail,
  EntryIntent,
  EntryPreview,
  ExportKind,
  FinancialPeriod,
  FinancialYear,
  FinancialYearInput,
  FyCloseResult,
  Invoice,
  Ledger,
  LedgerStatement,
  LedgerView,
  MasterLedgerInput,
  MasterLedgerPatch,
  OpeningBalances,
  OpeningBalancesInput,
  OpeningStock,
  OpeningStockInput,
  PartiesList,
  PartyInput,
  PartyPatch,
  PartyRow,
  ProfitAndLoss,
  ReverseVoucherInput,
  ReviewedInvoice,
  StockItemFromLine,
  StockItemFromLineInput,
  StockGroup,
  StockGroupInput,
  StockGroupPatch,
  StockItemInput,
  StockItemPatch,
  StockItemRow,
  StockList,
  StockMapping,
  StockMappingInput,
  StockMappingResult,
  StockMappingsQuery,
  StockMovements,
  TrialBalance,
  UploadResult,
  UploadedDocument,
  Voucher,
  VoucherStatus,
  VoucherInvoiceEdit,
  VoucherType,
} from "./types";

export * from "./types";
import { ApiError } from "./errors";
export { ApiError };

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

// ——— extraction / import / recompute ————————————————————
/** 409 `storage_limit_reached` (plan 0023 AC8) carries the sentence to show. */
export const extract = (files: File[]) =>
  apiUpload<UploadResult>("/api/v1/extract", files, [409]).catch((err: unknown) => {
    if (err instanceof ApiError) {
      const d = err.detail as { code?: string; message?: string } | undefined;
      if (d?.code === "storage_limit_reached" && d.message)
        throw new ApiError(d.message, err.status, d);
    }
    throw err;
  });
export const recompute = (invoices: Invoice[]) =>
  apiPost<Invoice[]>("/api/v1/recompute", { invoices });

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

export const listVouchers = (status?: VoucherStatus, invoiceNo?: string) => {
  const params = new URLSearchParams();
  if (status) params.set("status", status);
  if (invoiceNo?.trim()) params.set("invoice_no", invoiceNo.trim());
  const qs = params.toString();
  return apiFetch<{ vouchers: Voucher[] }>(
    `/api/v1/vouchers${qs ? `?${qs}` : ""}`
  ).then((r) => r.vouchers);
};
/**
 * Plan 0018 A-C2: edit a draft's invoice fields (`""` clears). 404/409 (not a
 * draft)/422 (bad value) come back as refusals the caller explains.
 */
export const updateVoucherInvoice = (id: string, patch: VoucherInvoiceEdit) =>
  apiFetch<OneVoucher>(
    `/api/v1/vouchers/${id_(id)}`,
    jsonInit("PUT", patch),
    [404, 409, 422]
  ).then(unwrapVoucher);
export const getVoucher = (id: string) =>
  apiFetch<OneVoucher>(`/api/v1/vouchers/${id_(id)}`).then(unwrapVoucher);
/** 409/422 (locked period, unbalanced…) are explained by `postWithReason`. */
export const postVoucher = (id: string) =>
  apiPost<OneVoucher>(`/api/v1/vouchers/${id_(id)}/post`, {}, [409, 422]).then(
    unwrapVoucher
  );
export const cancelVoucher = (id: string, input: CancelVoucherInput) =>
  apiPost<OneVoucher>(`/api/v1/vouchers/${id_(id)}/cancel`, input, [409, 422]).then(
    unwrapVoucher
  );
export const reverseVoucher = (id: string, input: ReverseVoucherInput) =>
  apiPost<OneVoucher>(`/api/v1/vouchers/${id_(id)}/reverse`, input, [409, 422]).then(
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
const ENTRY_REFUSALS = [404, 409, 422]; // 409: note limits (plan 0018 B-C4)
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
/**
 * Close `fyId` and carry its balances into `newFyId` (the next year). The
 * whole response: the opening voucher + S8 `stock` (carried stock).
 */
export const closeFinancialYear = (fyId: string, newFyId: string) =>
  apiPost<FyCloseResult>(
    `${fyPath(fyId)}/close`,
    { new_fy_id: newFyId },
    PERIOD_REFUSALS
  );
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

// ——— Masters (plan 0011, ADR-0029) ——————————————————————————————————
/**
 * Refusals a Masters screen shows inline (`withReason`): 403 (a stale role),
 * 404 (gone), 409 (name/GSTIN taken, in use, system…), 422 (bad field).
 */
const MASTERS_REFUSALS = [403, 404, 409, 422];
const fyQuery = (fyId?: string | null) => (fyId ? `?fy_id=${id_(fyId)}` : "");
const jsonInit = (method: string, body: unknown): RequestInit => ({
  method,
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

/** M1 — omitted FY → the company's current FY (409 when it has none). */
export const getChartOfAccounts = (fyId?: string | null) =>
  apiFetch<{ chart: ChartOfAccounts }>(
    `/api/v1/chart-of-accounts${fyQuery(fyId)}`,
    undefined,
    [409]
  ).then((r) => r.chart);
/** M2 */
export const listParties = (fyId?: string | null) =>
  apiFetch<{ parties: PartiesList }>(
    `/api/v1/parties${fyQuery(fyId)}`,
    undefined,
    [409]
  ).then((r) => r.parties);
/** M3 — any group; the kind follows the group. */
export const createMasterLedger = (input: MasterLedgerInput) =>
  apiPost<{ ledger: Ledger }>(
    "/api/v1/masters/ledgers",
    input,
    MASTERS_REFUSALS
  ).then((r) => r.ledger);
/** M4 — rename and/or move (move only while unused). */
export const updateMasterLedger = (ledgerId: string, patch: MasterLedgerPatch) =>
  apiFetch<{ ledger: Ledger }>(
    `/api/v1/masters/ledgers/${id_(ledgerId)}`,
    jsonInit("PATCH", patch),
    MASTERS_REFUSALS
  ).then((r) => r.ledger);
/** M8 — 204; only while M1 `can_delete`. */
export const deleteMasterLedger = (ledgerId: string) =>
  apiFetch<void>(
    `/api/v1/masters/ledgers/${id_(ledgerId)}`,
    { method: "DELETE" },
    MASTERS_REFUSALS
  );
/** M5 */
export const createParty = (input: PartyInput) =>
  apiPost<{ party: PartyRow }>("/api/v1/parties", input, MASTERS_REFUSALS).then(
    (r) => r.party
  );
/** M6 — only the changed keys. */
export const updateParty = (partyId: string, patch: PartyPatch) =>
  apiFetch<{ party: PartyRow }>(
    `/api/v1/parties/${id_(partyId)}`,
    jsonInit("PATCH", patch),
    MASTERS_REFUSALS
  ).then((r) => r.party);
/** M9 — 204; deletes the party and its ledger, only while M2 `can_delete`. */
export const deleteParty = (partyId: string) =>
  apiFetch<void>(
    `/api/v1/parties/${id_(partyId)}`,
    { method: "DELETE" },
    MASTERS_REFUSALS
  );

export interface StatementQuery {
  fyId?: string | null;
  from?: string | null;
  to?: string | null;
}
/** M7 — 404 (unknown ledger) / 409 (no FY) / 422 (dates, too many rows). */
export const getLedgerStatement = (ledgerId: string, q: StatementQuery = {}) => {
  const params = new URLSearchParams();
  if (q.fyId) params.set("fy_id", q.fyId);
  if (q.from) params.set("from", q.from);
  if (q.to) params.set("to", q.to);
  const qs = params.toString();
  return apiFetch<{ statement: LedgerStatement }>(
    `/api/v1/ledgers/${id_(ledgerId)}/statement${qs ? `?${qs}` : ""}`,
    undefined,
    [404, 409, 422]
  ).then((r) => r.statement);
};

// ——— Account groups (plan 0015 G2–G4, ADR-0035) ———————————————————
/** G2 — 409 (name taken) / 422 (no parent, locked parent). */
export const createAccountGroup = (input: AccountGroupInput) =>
  apiPost<{ account_group: AccountGroup }>(
    "/api/v1/masters/account-groups",
    input,
    MASTERS_REFUSALS
  ).then((r) => r.account_group);
/** G3 — only the changed keys. */
export const updateAccountGroup = (groupId: string, patch: AccountGroupPatch) =>
  apiFetch<{ account_group: AccountGroup }>(
    `/api/v1/masters/account-groups/${id_(groupId)}`,
    jsonInit("PATCH", patch),
    MASTERS_REFUSALS
  ).then((r) => r.account_group);
/** G4 — 204; built-in or non-empty groups are refused (409). */
export const deleteAccountGroup = (groupId: string) =>
  apiFetch<void>(
    `/api/v1/masters/account-groups/${id_(groupId)}`,
    { method: "DELETE" },
    MASTERS_REFUSALS
  );

// ——— Stock (plan 0012, ADR-0030) ——————————————————————————————————
export interface StockQuery {
  fyId?: string | null;
  asOf?: string | null;
  /** plan 0015: that stock group and everything under it */
  groupId?: string | null;
}
/** S1 — 409 (no FY) / 422 (as_of outside the FY). */
export const getStockItems = (q: StockQuery = {}) => {
  const params = new URLSearchParams();
  if (q.fyId) params.set("fy_id", q.fyId);
  if (q.asOf) params.set("as_of", q.asOf);
  if (q.groupId) params.set("group_id", q.groupId);
  const qs = params.toString();
  return apiFetch<{ stock: StockList }>(
    `/api/v1/stock-items${qs ? `?${qs}` : ""}`,
    undefined,
    [409, 422]
  ).then((r) => r.stock);
};
/** S2 */
export const createStockItem = (input: StockItemInput) =>
  apiPost<{ item: StockItemRow }>(
    "/api/v1/stock-items",
    input,
    MASTERS_REFUSALS
  ).then((r) => r.item);
/** S3 — only the changed keys. */
export const updateStockItem = (itemId: string, patch: StockItemPatch) =>
  apiFetch<{ item: StockItemRow }>(
    `/api/v1/stock-items/${id_(itemId)}`,
    jsonInit("PATCH", patch),
    MASTERS_REFUSALS
  ).then((r) => r.item);
/** S4 — 204; only while S1 `can_delete`. */
export const deleteStockItem = (itemId: string) =>
  apiFetch<void>(
    `/api/v1/stock-items/${id_(itemId)}`,
    { method: "DELETE" },
    MASTERS_REFUSALS
  );
// ——— Stock groups (plan 0015 SG1–SG4, ADR-0035) ———————————————————
/** SG1 — ordered by name; 409 when stock is off. */
export const listStockGroups = () =>
  apiFetch<{ stock_groups: StockGroup[] }>(
    "/api/v1/stock-groups",
    undefined,
    [409]
  ).then((r) => r.stock_groups);
/** SG2 — 409 (name taken) / 422. */
export const createStockGroup = (input: StockGroupInput) =>
  apiPost<{ stock_group: StockGroup }>(
    "/api/v1/stock-groups",
    input,
    MASTERS_REFUSALS
  ).then((r) => r.stock_group);
/** SG3 — only the changed keys. */
export const updateStockGroup = (groupId: string, patch: StockGroupPatch) =>
  apiFetch<{ stock_group: StockGroup }>(
    `/api/v1/stock-groups/${id_(groupId)}`,
    jsonInit("PATCH", patch),
    MASTERS_REFUSALS
  ).then((r) => r.stock_group);
/** SG4 — 204; refused (409) while it has items or sub-groups. */
export const deleteStockGroup = (groupId: string) =>
  apiFetch<void>(
    `/api/v1/stock-groups/${id_(groupId)}`,
    { method: "DELETE" },
    MASTERS_REFUSALS
  );

/** S6 GET — the earliest FY's opening stock. */
export const getOpeningStock = () =>
  apiFetch<{ opening_stock: OpeningStock }>(
    "/api/v1/stock/opening",
    undefined,
    [409]
  ).then((r) => r.opening_stock);
/** S6 PUT — the FULL set; 403/409 (not editable)/422 shown inline. */
export const setOpeningStock = (input: OpeningStockInput) =>
  apiFetch<{ opening_stock: OpeningStock }>(
    "/api/v1/stock/opening",
    jsonInit("PUT", input),
    MASTERS_REFUSALS
  ).then((r) => r.opening_stock);

export interface MovementsQuery {
  fyId?: string | null;
  from?: string | null;
  to?: string | null;
}
/** S7 — 404 (unknown item) / 409 (no FY) / 422 (dates, too many rows). */
export const getStockMovements = (itemId: string, q: MovementsQuery = {}) => {
  const params = new URLSearchParams();
  if (q.fyId) params.set("fy_id", q.fyId);
  if (q.from) params.set("from", q.from);
  if (q.to) params.set("to", q.to);
  const qs = params.toString();
  return apiFetch<{ movements: StockMovements }>(
    `/api/v1/stock-items/${id_(itemId)}/movements${qs ? `?${qs}` : ""}`,
    undefined,
    [404, 409, 422]
  ).then((r) => r.movements);
};

// ——— Inbox stock items (plan 0012b, ADR-0031) ——————————————————————
/** T3 — 403 (clerk on an existing mapping) / 404 / 422 shown inline. */
export const putStockMapping = (input: StockMappingInput) =>
  apiFetch<StockMappingResult>(
    "/api/v1/stock-mappings",
    jsonInit("PUT", input),
    MASTERS_REFUSALS
  );
/** T4 — 204; masters:write. */
export const deleteStockMapping = (mappingId: string) =>
  apiFetch<void>(
    `/api/v1/stock-mappings/${id_(mappingId)}`,
    { method: "DELETE" },
    MASTERS_REFUSALS
  );
/** T5 */
export const getStockMappings = (q: StockMappingsQuery = {}) => {
  const params = new URLSearchParams();
  if (q.stockItemId) params.set("stock_item_id", q.stockItemId);
  if (q.notStock) params.set("not_stock", "true");
  if (q.partyId) params.set("party_id", q.partyId);
  const qs = params.toString();
  return apiFetch<{ mappings: StockMapping[] }>(
    `/api/v1/stock-mappings${qs ? `?${qs}` : ""}`
  ).then((r) => r.mappings);
};
/** T6 — 201 `{item, mapping}`; 403/404/409/422 shown inline. */
export const createItemFromLine = (
  documentId: string,
  invoiceIndex: number,
  lineIndex: number,
  input: StockItemFromLineInput
) =>
  apiPost<StockItemFromLine>(
    `/api/v1/documents/${id_(documentId)}/invoices/${invoiceIndex}/items/${lineIndex}/stock-item`,
    input,
    MASTERS_REFUSALS
  );

// ——— Reports (plan 0014, ADR-0033) ——————————————————————————————————
/** 404 (FY not found) / 409 (no FY) / 422 (dates, page, q) shown inline. */
const REPORT_REFUSALS = [404, 409, 422];
/** `?k=v` for the values that are set; omitted ones take the server default. */
const reportQuery = (values: Record<string, string | null | undefined>) => {
  const params = new URLSearchParams();
  for (const [k, v] of Object.entries(values)) if (v) params.set(k, v);
  const qs = params.toString();
  return qs ? `?${qs}` : "";
};

export interface DayBookQuery {
  fyId?: string | null;
  from?: string | null;
  to?: string | null;
  q?: string | null;
  /** default true; only `false` is sent */
  includeCancelled?: boolean;
  page?: number;
  pageSize?: number;
}
/** R1 */
export const getDayBook = (q: DayBookQuery = {}) =>
  apiFetch<{ day_book: DayBook }>(
    `/api/v1/reports/day-book${reportQuery({
      fy_id: q.fyId,
      from: q.from,
      to: q.to,
      q: q.q,
      include_cancelled: q.includeCancelled === false ? "false" : null,
      page: q.page?.toString(),
      page_size: q.pageSize?.toString(),
    })}`,
    undefined,
    REPORT_REFUSALS
  ).then((r) => r.day_book);

export interface ProfitAndLossQuery {
  fyId?: string | null;
  from?: string | null;
  to?: string | null;
}
/** R2 */
export const getProfitAndLoss = (q: ProfitAndLossQuery = {}) =>
  apiFetch<{ profit_and_loss: ProfitAndLoss }>(
    `/api/v1/reports/profit-and-loss${reportQuery({
      fy_id: q.fyId,
      from: q.from,
      to: q.to,
    })}`,
    undefined,
    REPORT_REFUSALS
  ).then((r) => r.profit_and_loss);

export interface BalanceSheetQuery {
  fyId?: string | null;
  asOf?: string | null;
}
/** R3 */
export const getBalanceSheet = (q: BalanceSheetQuery = {}) =>
  apiFetch<{ balance_sheet: BalanceSheet }>(
    `/api/v1/reports/balance-sheet${reportQuery({
      fy_id: q.fyId,
      as_of: q.asOf,
    })}`,
    undefined,
    REPORT_REFUSALS
  ).then((r) => r.balance_sheet);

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
