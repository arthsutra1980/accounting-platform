/** Plan 0023 AC8: the active company's storage use and effective limit. */
import { adminMock } from "./admin-mock";
import { authMockEnabled } from "./auth";
import { apiFetch } from "./client";

export interface CompanyStorage {
  used_bytes: number;
  /** null: unlimited */
  limit_bytes: number | null;
  percent: number | null;
  warn_percent: number;
}

/** 403: no documents:read; 404: no such route. Both just mean "show nothing". */
export const STORAGE_QUIET = [403, 404];

export function getCompanyStorage(): Promise<CompanyStorage> {
  if (authMockEnabled()) return adminMock.companyStorage();
  return apiFetch("/api/v1/company/storage", undefined, STORAGE_QUIET);
}
