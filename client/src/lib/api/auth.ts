/**
 * Auth / onboarding / user-management API (ADR-0018 endpoint surface).
 *
 * Delegates to the dev mock when `authMockEnabled()` is true, otherwise hits the
 * real cookie-session backend (all routes under `/api`, signed httpOnly session
 * cookie). The backend wire shapes differ a little from the UI's internal model
 * (flat `active_*_id` + separate `orgs`/`memberships`/`companies`, `grants` vs
 * `roles`, `action` on user PATCH); the mappers below are the single place that
 * reconciliation lives, so screens and the mock both speak one internal shape.
 */
import { API_BASE, apiFetch } from "./client";
import { ApiError, friendlyMessage } from "./errors";
import { authMock } from "./auth-mock";
import { redirectIfSuspended } from "./suspension";
import type {
  AcceptReason,
  AcceptResult,
  AuthMe,
  CompanyRef,
  CreateCompanyInput,
  CreateCompanyResult,
  CreateOrgResult,
  DocumentRow,
  InviteInput,
  Invitation,
  Member,
  MembershipStatus,
  OrgRef,
  OrgType,
  Role,
  SessionUser,
  SuspensionNotice,
} from "./auth-types";
import type {
  CreatedFinancialYear,
  GstFilingFrequency,
  RegistrationType,
} from "./types";

/**
 * Mock is on when NEXT_PUBLIC_AUTH_MOCK=1, or in development unless it is "0".
 * Flip NEXT_PUBLIC_AUTH_MOCK=0 once the real backend auth endpoints are live.
 */
export function authMockEnabled(): boolean {
  const flag = process.env.NEXT_PUBLIC_AUTH_MOCK;
  if (flag === "1") return true;
  if (flag === "0") return false;
  return process.env.NODE_ENV === "development";
}

const JSON_HEADERS = { "Content-Type": "application/json" };

// ——— backend wire shapes (what /api returns) ————————————————————————
interface WireMembership {
  id: string;
  org_id: string;
  company_id: string | null;
  role: Role;
  status: MembershipStatus;
}
interface WireMe {
  user: SessionUser;
  memberships: WireMembership[];
  orgs: { id: string; name: string; org_type?: OrgType }[];
  companies: {
    id: string;
    name: string;
    gstin?: string;
    state_code?: string;
    registration_type?: RegistrationType;
    gst_filing_frequency?: GstFilingFrequency;
  }[];
  active_org_id: string | null;
  active_company_id: string | null;
}

/** Map the backend /auth/me payload into the UI's internal AuthMe model. */
function mapMe(w: WireMe): AuthMe {
  const orgScopedRole = (orgId: string): Role | null =>
    w.memberships.find((m) => m.org_id === orgId && m.company_id === null)
      ?.role ?? null;

  const companyRole = (orgId: string, companyId: string): Role | null =>
    w.memberships.find((m) => m.company_id === companyId)?.role ??
    orgScopedRole(orgId);

  const orgs: OrgRef[] = w.orgs.map((o) => {
    // /me only returns the active org's companies; others fill in on switch.
    const companies: CompanyRef[] =
      o.id === w.active_org_id
        ? w.companies.map((c) => ({
            id: c.id,
            name: c.name,
            gstin: c.gstin,
            state_code: c.state_code,
            registration_type: c.registration_type,
            gst_filing_frequency: c.gst_filing_frequency,
            role: companyRole(o.id, c.id),
          }))
        : [];
    return { id: o.id, name: o.name, role: orgScopedRole(o.id), companies };
  });

  return {
    user: w.user,
    active: { org_id: w.active_org_id, company_id: w.active_company_id },
    orgs,
  };
}

/** The browser-navigation URL to start Google sign-in. */
export function loginUrl(returnTo?: string): string {
  if (authMockEnabled()) return "/login?mock=1";
  void returnTo; // backend redirects to APP_BASE_URL after callback
  return `${API_BASE}/api/v1/auth/login`;
}

export async function getMe(): Promise<AuthMe> {
  if (authMockEnabled()) return authMock.me();
  // Raw fetch: a 401 here is the normal "not signed in" signal on first load,
  // not an error — handle it quietly instead of logging it like a failure.
  let res: Response;
  try {
    res = await fetch(`${API_BASE}/api/v1/auth/me`, { credentials: "include" });
  } catch {
    throw new ApiError(friendlyMessage(0), 0);
  }
  if (res.status === 401) {
    const body = await res.json().catch(() => null);
    redirectIfSuspended(401, body?.detail);
    throw new ApiError("Not signed in", 401);
  }
  if (!res.ok) {
    console.error(`[api] GET /api/v1/auth/me → ${res.status}`);
    throw new ApiError(friendlyMessage(res.status), res.status);
  }
  return mapMe((await res.json()) as WireMe);
}

/** No session needed. null = bad or expired token. */
export async function getSuspensionNotice(
  token: string
): Promise<SuspensionNotice | null> {
  if (authMockEnabled()) return authMock.suspensionNotice(token);
  try {
    return await apiFetch<SuspensionNotice>(
      `/api/v1/auth/suspension-notice?token=${encodeURIComponent(token)}`,
      { cache: "no-store" },
      [404]
    );
  } catch (err) {
    if (err instanceof ApiError && err.status === 404) return null;
    throw err;
  }
}

export function logout(): Promise<void> {
  return authMockEnabled()
    ? authMock.logout()
    : apiFetch<void>("/api/v1/auth/logout", { method: "POST" });
}

export function setActiveOrg(orgId: string): Promise<AuthMe> {
  if (authMockEnabled()) return authMock.setActiveOrg(orgId);
  return apiFetch<unknown>("/api/v1/session/active-org", {
    method: "POST",
    headers: JSON_HEADERS,
    body: JSON.stringify({ org_id: orgId }),
  }).then(getMe); // refetch /me for the new org's companies + roles
}

export function setActiveCompany(companyId: string): Promise<AuthMe> {
  if (authMockEnabled()) return authMock.setActiveCompany(companyId);
  return apiFetch<unknown>("/api/v1/session/active-company", {
    method: "POST",
    headers: JSON_HEADERS,
    body: JSON.stringify({ company_id: companyId }),
  }).then(getMe);
}

export function createOrg(
  name: string,
  orgType: OrgType = "business"
): Promise<CreateOrgResult> {
  if (authMockEnabled()) return authMock.createOrg(name);
  return apiFetch<{ org: { id: string; name: string }; active_org_id: string }>(
    "/api/v1/orgs",
    {
      method: "POST",
      headers: JSON_HEADERS,
      body: JSON.stringify({ name, org_type: orgType }),
    }
  ).then((r) => ({
    org: r.org,
    active: { org_id: r.active_org_id, company_id: null },
  }));
}

/** The mock's first FY (dev only): what K3 would create from `fy_start`. */
function mockFirstYear(fyStart: string): CreatedFinancialYear {
  const y = Number(fyStart.slice(0, 4));
  const end = new Date(Date.UTC(y + 1, Number(fyStart.slice(5, 7)) - 1, 0));
  return {
    id: `fy_${fyStart}`,
    start_date: fyStart,
    end_date: end.toISOString().slice(0, 10),
    label: `FY ${y}-${String((y + 1) % 100).padStart(2, "0")}`,
    status: "open",
  };
}

/**
 * AC1. The session moves to the new company on the server; the caller refetches
 * /me (separately, so a failed refetch never reads as a failed create).
 */
export async function createCompany(
  orgId: string,
  input: CreateCompanyInput
): Promise<CreateCompanyResult> {
  if (authMockEnabled()) {
    await authMock.createCompany(orgId, input);
    return { financial_year: mockFirstYear(input.fy_start) };
  }
  const res = await apiFetch<{ financial_year?: CreatedFinancialYear }>(
    `/api/v1/orgs/${orgId}/companies`,
    {
      method: "POST",
      headers: JSON_HEADERS,
      body: JSON.stringify(input),
    },
    [409, 422] // shown on the form
  );
  return { financial_year: res.financial_year ?? null };
}

export function listMembers(orgId: string): Promise<Member[]> {
  if (authMockEnabled()) return authMock.listMembers(orgId);
  return apiFetch<{ users: WireUserRow[] }>(`/api/v1/orgs/${orgId}/users`).then(
    (r) => r.users.map(mapMember)
  );
}

interface WireUserRow extends WireMembership {
  user_id?: string;
  user: { id: string; email: string; name: string } | null;
}
function mapMember(row: WireUserRow): Member {
  return {
    membership_id: row.id,
    user: row.user ?? { id: row.user_id ?? "", email: "", name: "(unknown)" },
    company_id: row.company_id,
    company_name: null, // resolved from the org's companies in the UI
    role: row.role,
    status: row.status,
  };
}

interface WireInvitation {
  id: string;
  email: string;
  status: Invitation["status"];
  expires_at: string;
}
const mapInvitation = (w: WireInvitation): Invitation => ({
  id: w.id,
  email: w.email,
  status: w.status,
  expires_at: w.expires_at,
});

export function invite(orgId: string, input: InviteInput): Promise<Invitation> {
  if (authMockEnabled()) return authMock.invite(orgId, input);
  return apiFetch<WireInvitation>(`/api/v1/orgs/${orgId}/invitations`, {
    method: "POST",
    headers: JSON_HEADERS,
    body: JSON.stringify({ email: input.email, grants: input.roles }),
  }).then(mapInvitation);
}

export function resendInvite(
  orgId: string,
  invId: string
): Promise<Invitation> {
  if (authMockEnabled()) return authMock.resendInvite(invId);
  return apiFetch<WireInvitation>(
    `/api/v1/orgs/${orgId}/invitations/${invId}/resend`,
    { method: "POST" }
  ).then(mapInvitation);
}

export function patchMember(
  orgId: string,
  membershipId: string,
  patch: { role?: Role; company_id?: string; status?: "revoked" }
): Promise<Member> {
  if (authMockEnabled()) return authMock.patchMember(orgId, membershipId, patch);
  const body =
    patch.status === "revoked"
      ? { membership_id: membershipId, action: "revoke" }
      : {
          membership_id: membershipId,
          action: "reassign",
          role: patch.role,
          company_id: patch.company_id,
        };
  return apiFetch<{ membership: WireUserRow }>(`/api/v1/orgs/${orgId}/users`, {
    method: "PATCH",
    headers: JSON_HEADERS,
    body: JSON.stringify(body),
  }).then((r) => mapMember(r.membership));
}

const ACCEPT_REASONS: AcceptReason[] = [
  "invalid",
  "expired",
  "used",
  "revoked",
  "mismatch",
];

export async function acceptInvite(token: string): Promise<AcceptResult> {
  if (authMockEnabled()) return authMock.acceptInvite(token);
  // Raw fetch: acceptance carries a machine-readable `detail.code` on error
  // (invalid/used/revoked/expired/mismatch) that the sanitized apiFetch drops.
  let res: Response;
  try {
    res = await fetch(`${API_BASE}/api/v1/invitations/accept`, {
      method: "POST",
      headers: JSON_HEADERS,
      credentials: "include",
      body: JSON.stringify({ token }),
    });
  } catch {
    return { activated: false, reason: "invalid" };
  }
  const body = await res.json().catch(() => ({}));
  redirectIfSuspended(res.status, body?.detail);
  if (res.ok) {
    return {
      activated: !!body.ok,
      active: { org_id: body.org_id ?? null, company_id: null },
    };
  }
  const code: unknown = body?.detail?.code;
  const reason =
    typeof code === "string" && ACCEPT_REASONS.includes(code as AcceptReason)
      ? (code as AcceptReason)
      : "invalid";
  return { activated: false, reason };
}

export function listDocuments(): Promise<DocumentRow[]> {
  if (authMockEnabled()) return authMock.listDocuments();
  return apiFetch<{ documents: DocumentRow[] }>("/api/v1/documents").then(
    (r) => r.documents
  );
}
