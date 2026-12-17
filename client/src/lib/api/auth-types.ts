/**
 * Identity / tenancy contract (ADR-0015/0016/0017/0018).
 * Mirrors the backend auth surface documented in memory/design.md
 * ("Auth integration architecture"). Kept in sync by hand for now.
 *
 * Full contract (incl. the dev mock) is recorded in the shared session notes:
 * side-session-notes/.../frontend-auth-contract.md
 */
import type {
  CreatedFinancialYear,
  GstFilingFrequency,
  RegistrationType,
} from "./types";

/** The 8 SRS roles, slugged. `null` membership role = plain member. */
export type Role =
  | "platform_admin"
  | "org_admin"
  | "ca_professional"
  | "accountant"
  | "business_owner"
  | "finance_manager"
  | "auditor"
  | "data_entry_operator";

export type OrgType = "business" | "ca_firm";

/** A user account (plan 0023 AC5); `disabled` is treated like `suspended`. */
export type UserStatus = "active" | "invited" | "suspended" | "disabled";
/** A membership (invitation / revoke), not the account. */
export type MembershipStatus = "active" | "invited" | "revoked";

export interface SessionUser {
  id: string;
  email: string;
  name: string;
  status: UserStatus;
  /** plan 0023: the LedgerFlow team; only shows the Admin entry, the server enforces */
  is_platform_admin: boolean;
}

export interface CompanyRef {
  id: string;
  name: string;
  gstin?: string;
  state_code?: string;
  registration_type?: RegistrationType;
  gst_filing_frequency?: GstFilingFrequency;
  /** caller's role in this company (admins see an effective role) */
  role: Role | null;
}

export interface OrgRef {
  id: string;
  name: string;
  /** caller's org-scoped role, or null if only company-scoped */
  role: Role | null;
  companies: CompanyRef[];
}

export interface ActiveContext {
  org_id: string | null;
  company_id: string | null;
}

/** GET /auth/me (and the body returned by org/company switch). */
export interface AuthMe {
  user: SessionUser;
  active: ActiveContext;
  orgs: OrgRef[];
}

// ——— onboarding + user management ————————————————————————————————————

export interface CreateOrgResult {
  org: { id: string; name: string };
  active: ActiveContext;
}

/** K3: the onboarding result — the refreshed session and the first FY. */
export interface CreateCompanyResult {
  /** null only from an older backend that doesn't create it */
  financial_year: CreatedFinancialYear | null;
}

export interface CreateCompanyInput {
  name: string;
  gstin: string;
  pan: string;
  fy_start: string; // ISO date, e.g. "2026-04-01"
  // plan 0020 AC1: all optional, the server has the defaults
  /** read from the GSTIN when there is one; required without */
  state_code?: string;
  registration_type?: RegistrationType;
  gst_filing_frequency?: GstFilingFrequency;
  stock_enabled?: boolean;
  address?: string;
  pincode?: string;
}

export interface Member {
  membership_id: string;
  user: { id: string; email: string; name: string };
  company_id: string | null;
  company_name: string | null;
  role: Role;
  status: MembershipStatus;
}

export interface Invitation {
  id: string;
  email: string;
  status: "pending" | "accepted" | "revoked" | "expired";
  expires_at: string;
}

export interface InviteGrant {
  company_id: string;
  role: Role;
}

export interface InviteInput {
  email: string;
  roles: InviteGrant[];
}

export type AcceptReason =
  | "invalid"
  | "expired"
  | "used"
  | "revoked"
  | "mismatch";

export interface AcceptResult {
  activated: boolean;
  active?: ActiveContext;
  reason?: AcceptReason;
}

/** The backend's document status machine (domain/document_status.py). */
export type DocumentStatus =
  | "uploaded"
  | "queued"
  | "processing"
  | "extracted"
  | "reviewed"
  | "partially_bridged"
  | "bridged"
  | "failed"
  | "rejected_duplicate";

/** A voucher made from a document. A reversed one stays `posted`. */
export interface DocumentVoucher {
  id: string;
  status: string;
  number: string | null;
  source_item_key: number | null;
  voucher_type_id: string;
  reversal_voucher_id: string | null;
}

/**
 * One inbox row (GET /api/v1/documents, newest first; discarded documents are
 * left out). A file with several invoices shows the first one's party and
 * number, and the sum of all the totals.
 */
export interface DocumentRow {
  id: string;
  filename: string;
  kind: string;
  status: DocumentStatus;
  created_at: string | null;
  /** always null today: the reader reports no OCR confidence */
  confidence: number | null;
  vouchers: DocumentVoucher[];
  /** 0 until the file has been read, and for a failed one */
  invoice_count: number;
  party_name: string | null;
  invoice_number: string | null;
  total: number | null;
  /**
   * true if approving would create a party ledger for any invoice in the file;
   * null when unknown (not an invoice, or nothing read yet) — show nothing
   */
  party_is_new: boolean | null;
  /**
   * plan 0012b T2: true if any line of any invoice still needs a stock item;
   * null for non-invoices, no reading or stock off (absent on older payloads)
   */
  has_new_item?: boolean | null;
  /** queued/processing and untouched for over 30 min: it may be re-queued */
  stale: boolean;
}

/** GET /auth/suspension-notice (plan 0023 AC2), read live. */
export type SuspensionNotice =
  | { kind: "user" | "org"; active: true }
  | {
      kind: "user" | "org";
      active?: false;
      message: string;
      reason: string | null;
      org_name?: string;
      suspended_at: string | null;
    };

/** Human labels for roles (UI). */
export const ROLE_LABELS: Record<Role, string> = {
  platform_admin: "Platform Admin",
  org_admin: "Org Admin",
  ca_professional: "CA / Tax Professional",
  accountant: "Accountant",
  business_owner: "Business Owner",
  finance_manager: "Finance Manager",
  auditor: "Auditor",
  data_entry_operator: "Data Entry Operator",
};

/** Roles an admin can assign when inviting workers. */
export const ASSIGNABLE_ROLES: Role[] = [
  "ca_professional",
  "accountant",
  "business_owner",
  "finance_manager",
  "auditor",
  "data_entry_operator",
];

/** Roles that may open admin-only screens (Users & access). */
export const ADMIN_ROLES: Role[] = ["platform_admin", "org_admin"];
