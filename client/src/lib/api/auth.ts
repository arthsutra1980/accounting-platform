/**
 * Auth / onboarding / user-management API (ADR-0018 endpoint surface).
 *
 * Delegates to the dev mock when `authMockEnabled()` is true, otherwise hits the
 * real cookie-session backend. Either way the response shapes are identical
 * (see auth-types.ts + the shared session-notes contract).
 */
import { API_BASE, apiFetch } from "./client";
import { authMock } from "./auth-mock";
import type {
  AcceptResult,
  AuthMe,
  CreateCompanyInput,
  CreateOrgResult,
  DocumentRow,
  InviteInput,
  Invitation,
  Member,
  Role,
} from "./auth-types";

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

const PATCH_HEADERS = { "Content-Type": "application/json" };

/** The browser-navigation URL to start Google sign-in. */
export function loginUrl(returnTo?: string): string {
  if (authMockEnabled()) return "/login?mock=1";
  const qs = returnTo ? `?returnTo=${encodeURIComponent(returnTo)}` : "";
  return `${API_BASE}/auth/login${qs}`;
}

export function getMe(): Promise<AuthMe> {
  return authMockEnabled() ? authMock.me() : apiFetch<AuthMe>("/auth/me");
}

export function logout(): Promise<void> {
  return authMockEnabled()
    ? authMock.logout()
    : apiFetch<void>("/auth/logout", { method: "POST" });
}

export function setActiveOrg(orgId: string): Promise<AuthMe> {
  return authMockEnabled()
    ? authMock.setActiveOrg(orgId)
    : apiFetch<AuthMe>("/session/active-org", {
        method: "POST",
        headers: PATCH_HEADERS,
        body: JSON.stringify({ org_id: orgId }),
      });
}

export function setActiveCompany(companyId: string): Promise<AuthMe> {
  return authMockEnabled()
    ? authMock.setActiveCompany(companyId)
    : apiFetch<AuthMe>("/session/active-company", {
        method: "POST",
        headers: PATCH_HEADERS,
        body: JSON.stringify({ company_id: companyId }),
      });
}

export function createOrg(name: string): Promise<CreateOrgResult> {
  return authMockEnabled()
    ? authMock.createOrg(name)
    : apiFetch<CreateOrgResult>("/orgs", {
        method: "POST",
        headers: PATCH_HEADERS,
        body: JSON.stringify({ name }),
      });
}

export function createCompany(
  orgId: string,
  input: CreateCompanyInput
): Promise<AuthMe> {
  return authMockEnabled()
    ? authMock.createCompany(orgId, input)
    : apiFetch<AuthMe>(`/orgs/${orgId}/companies`, {
        method: "POST",
        headers: PATCH_HEADERS,
        body: JSON.stringify(input),
      });
}

export function listMembers(orgId: string): Promise<Member[]> {
  if (authMockEnabled()) return authMock.listMembers(orgId);
  return apiFetch<{ members: Member[] }>(`/orgs/${orgId}/users`).then(
    (r) => r.members
  );
}

export function invite(orgId: string, input: InviteInput): Promise<Invitation> {
  if (authMockEnabled()) return authMock.invite(orgId, input);
  return apiFetch<{ invitation: Invitation }>(`/orgs/${orgId}/invitations`, {
    method: "POST",
    headers: PATCH_HEADERS,
    body: JSON.stringify(input),
  }).then((r) => r.invitation);
}

export function resendInvite(
  orgId: string,
  invId: string
): Promise<Invitation> {
  if (authMockEnabled()) return authMock.resendInvite(invId);
  return apiFetch<{ invitation: Invitation }>(
    `/orgs/${orgId}/invitations/${invId}/resend`,
    { method: "POST" }
  ).then((r) => r.invitation);
}

export function patchMember(
  orgId: string,
  membershipId: string,
  patch: { role?: Role; company_id?: string; status?: "revoked" }
): Promise<Member> {
  if (authMockEnabled()) return authMock.patchMember(orgId, membershipId, patch);
  return apiFetch<{ member: Member }>(`/orgs/${orgId}/users`, {
    method: "PATCH",
    headers: PATCH_HEADERS,
    body: JSON.stringify({ membership_id: membershipId, ...patch }),
  }).then((r) => r.member);
}

export function acceptInvite(token: string): Promise<AcceptResult> {
  return authMockEnabled()
    ? authMock.acceptInvite(token)
    : apiFetch<AcceptResult>("/invitations/accept", {
        method: "POST",
        headers: PATCH_HEADERS,
        body: JSON.stringify({ token }),
      });
}

export function listDocuments(): Promise<DocumentRow[]> {
  if (authMockEnabled()) return authMock.listDocuments();
  return apiFetch<{ documents: DocumentRow[] }>("/api/documents").then(
    (r) => r.documents
  );
}
