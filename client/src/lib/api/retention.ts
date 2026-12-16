/**
 * Plan 0021 — the original invoice file (AC1) and document retention (AC3–AC6).
 * In dev the in-memory mock answers (`authMockEnabled`), mirroring the frozen
 * contract including the 409 `confirm_lower`.
 */
import { API_BASE, apiFetch } from "./client";
import { ApiError } from "./errors";
import { authMockEnabled } from "./auth";
import { retentionMock } from "./retention-mock";

const JSON_HEADERS = { "Content-Type": "application/json" };
const id_ = encodeURIComponent;

// ——— AC1: the original file ————————————————————————————————————————
export interface OriginalUrl {
  url: string;
  content_type: string;
  filename: string;
  byte_size: number | null;
  expires_in: number;
}
export type OriginalProblem =
  | "no_original"
  | "original_deleted"
  | "not_available_here"
  | "storage_unavailable";
export type OriginalResult =
  | ({ kind: "ok" } & OriginalUrl)
  | { kind: OriginalProblem; message: string; deleted_on?: string };

const PROBLEMS: OriginalProblem[] = [
  "no_original",
  "original_deleted",
  "not_available_here",
  "storage_unavailable",
];

/** A root-relative link points at the API, not at this site. */
const resolveUrl = (url: string) => (url.startsWith("/") ? API_BASE + url : url);

/** Map an AC1 answer; a plain-string 404 ("Document not found") still throws. */
export async function getOriginalUrl(docId: string): Promise<OriginalResult> {
  if (authMockEnabled()) return retentionMock.original(docId);
  try {
    const ok = await apiFetch<OriginalUrl>(
      `/api/v1/documents/${id_(docId)}/original`,
      { cache: "no-store" },
      [404, 410, 503]
    );
    return { kind: "ok", ...ok, url: resolveUrl(ok.url) };
  } catch (e) {
    const d = e instanceof ApiError ? e.detail : undefined;
    if (d && typeof d === "object") {
      const { code, message, deleted_on } = d as {
        code?: string;
        message?: string;
        deleted_on?: string;
      };
      if (code && (PROBLEMS as string[]).includes(code))
        return {
          kind: code as OriginalProblem,
          message: message ?? "The original isn't available.",
          ...(deleted_on ? { deleted_on } : {}),
        };
    }
    throw e;
  }
}

// ——— AC3–AC6: retention ————————————————————————————————————————————
export type RetentionYears = 8 | 10 | 12;

export interface CompanyRetention {
  years: number;
  inherited: boolean;
  org_default_years: number;
  choices: number[];
  short_retention_days: number;
  grace_days: number;
  can_edit: boolean;
}
export interface RetentionPreview {
  years_after: number;
  lowering: boolean;
  eligible_count: number;
  /** YYYY-MM-DD: today + grace */
  delete_not_before: string;
}
export interface OrgRetention {
  years: number;
  choices: number[];
  can_edit: boolean;
  following_companies: number;
}
export interface ConfirmLower {
  code: "confirm_lower";
  eligible_count: number;
  delete_not_before: string;
  message: string;
}

/** The 409 the server sends until the client confirms the current count. */
export function confirmLowerOf(err: unknown): ConfirmLower | null {
  if (!(err instanceof ApiError) || err.status !== 409) return null;
  const d = err.detail as Partial<ConfirmLower> | undefined;
  return d && typeof d === "object" && d.code === "confirm_lower"
    ? (d as ConfirmLower)
    : null;
}

const send = <T>(path: string, method: string, body: unknown) =>
  apiFetch<T>(
    path,
    { method, headers: JSON_HEADERS, body: JSON.stringify(body) },
    [403, 409, 422]
  );

export function getCompanyRetention(): Promise<CompanyRetention> {
  if (authMockEnabled()) return retentionMock.getCompany();
  return apiFetch<CompanyRetention>("/api/v1/company/retention");
}
/** years null = follow the organization default */
export function previewCompanyRetention(
  years: RetentionYears | null
): Promise<RetentionPreview> {
  if (authMockEnabled()) return retentionMock.previewCompany(years);
  return send("/api/v1/company/retention/preview", "POST", { years });
}
export function patchCompanyRetention(
  years: RetentionYears | null,
  confirmEligibleCount?: number
): Promise<CompanyRetention> {
  if (authMockEnabled())
    return retentionMock.patchCompany(years, confirmEligibleCount);
  return send("/api/v1/company/retention", "PATCH", {
    years,
    ...(confirmEligibleCount !== undefined
      ? { confirm_eligible_count: confirmEligibleCount }
      : {}),
  });
}

export function getOrgRetention(orgId: string): Promise<OrgRetention> {
  if (authMockEnabled()) return retentionMock.getOrg();
  return apiFetch<OrgRetention>(`/api/v1/orgs/${id_(orgId)}/retention`);
}
export function previewOrgRetention(
  orgId: string,
  years: RetentionYears
): Promise<RetentionPreview> {
  if (authMockEnabled()) return retentionMock.previewOrg(years);
  return send(`/api/v1/orgs/${id_(orgId)}/retention/preview`, "POST", { years });
}
export function patchOrgRetention(
  orgId: string,
  years: RetentionYears,
  confirmEligibleCount?: number
): Promise<OrgRetention> {
  if (authMockEnabled())
    return retentionMock.patchOrg(years, confirmEligibleCount);
  return send(`/api/v1/orgs/${id_(orgId)}/retention`, "PATCH", {
    years,
    ...(confirmEligibleCount !== undefined
      ? { confirm_eligible_count: confirmEligibleCount }
      : {}),
  });
}
