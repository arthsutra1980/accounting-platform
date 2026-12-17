/**
 * Dev-only mock of the auth/onboarding backend (ADR-0018 endpoint surface).
 *
 * Active when NEXT_PUBLIC_AUTH_MOCK=1, or in development unless it is "0"
 * (see `authMockEnabled` in ./auth.ts). State persists in localStorage so the
 * onboarding → switch → invite flows survive reloads during a demo. Response
 * shapes match the documented contract exactly, so screens don't change when
 * the real backend lands — only the mock switch flips off.
 */
import { canAddCompany } from "@/lib/auth/permissions";
import { stateFromGstin } from "@/lib/states";

import { ApiError } from "./errors";
import type {
  AcceptResult,
  AuthMe,
  CreateCompanyInput,
  CreateOrgResult,
  DocumentRow,
  InviteInput,
  Invitation,
  Member,
  OrgRef,
  Role,
  SessionUser,
  SuspensionNotice,
} from "./auth-types";

const STORE_KEY = "lf_auth_mock_v1";

interface MockState {
  signedIn: boolean;
  user: SessionUser;
  active: { org_id: string | null; company_id: string | null };
  orgs: OrgRef[];
  members: Member[];
  invitations: Invitation[];
  documents: DocumentRow[];
}

function seed(): MockState {
  return {
    signedIn: false,
    user: {
      id: "u_demo",
      email: "demo@ledgerline.app",
      name: "Demo Owner",
      status: "active",
      // demo: lets the /admin screens be tried against the mock
      is_platform_admin: true,
    },
    active: { org_id: null, company_id: null },
    orgs: [],
    members: [],
    invitations: [],
    documents: [],
  };
}

/**
 * In-memory copy is the source of truth within a page/session; localStorage is
 * a best-effort mirror so a demo survives reloads. Keeping the in-memory copy
 * authoritative makes the sequence of async mutations deterministic.
 */
let mem: MockState | null = null;

function load(): MockState {
  if (mem) return mem;
  if (typeof window !== "undefined") {
    try {
      const raw = window.localStorage.getItem(STORE_KEY);
      if (raw) {
        mem = JSON.parse(raw) as MockState;
        return mem;
      }
    } catch {
      /* fall through to seed */
    }
  }
  mem = seed();
  return mem;
}

function save(s: MockState) {
  mem = s;
  if (typeof window === "undefined") return;
  try {
    window.localStorage.setItem(STORE_KEY, JSON.stringify(s));
  } catch {
    /* private mode — best effort */
  }
}

const delay = (ms = 220) => new Promise((r) => setTimeout(r, ms));
const rid = (p: string) => `${p}_${Math.random().toString(36).slice(2, 8)}`;

/**
 * AC3: an org-wide member sees every company, anyone else only the ones granted
 * to them (here: those carrying a role). By name, as the server lists them.
 */
function visibleOrg(o: OrgRef): OrgRef {
  return {
    ...o,
    companies: o.companies
      .filter((c) => o.role !== null || c.role !== null)
      .sort((a, b) => a.name.localeCompare(b.name)),
  };
}

function refuse(status: number, detail: string): never {
  throw new ApiError(detail, status, detail);
}

function meFrom(s: MockState): AuthMe {
  // Return a fresh `active` object (not the shared, in-place-mutated one) so
  // React Query's structural sharing detects a company/org switch and
  // re-renders — the real backend returns a fresh /auth/me payload, so this
  // keeps the mock faithful to it.
  return {
    user: s.user,
    active: { ...s.active },
    orgs: s.orgs.map(visibleOrg),
  };
}

export const authMock = {
  /** Simulate returning from Google: mark signed-in. */
  signIn() {
    const s = load();
    s.signedIn = true;
    save(s);
  },

  async me(): Promise<AuthMe> {
    await delay(120);
    const s = load();
    if (!s.signedIn) throw new ApiError("Not signed in", 401);
    return meFrom(s);
  },

  /** demo tokens: /login?error=suspended&notice=mock-user (mock-org, mock-active) */
  async suspensionNotice(token: string): Promise<SuspensionNotice | null> {
    await delay(120);
    const suspended_at = "2026-12-17T10:00:00Z";
    if (token === "mock-active") return { kind: "user", active: true };
    if (token === "mock-user")
      return {
        kind: "user",
        message: "Your access has been suspended. Contact support.",
        reason: "fraud report",
        suspended_at,
      };
    if (token === "mock-org")
      return {
        kind: "org",
        message: "Access to Sunrise Electronics has been suspended. Contact support.",
        reason: "unpaid invoices",
        org_name: "Sunrise Electronics",
        suspended_at,
      };
    return null;
  },

  async logout(): Promise<void> {
    await delay();
    const s = load();
    s.signedIn = false;
    s.active = { org_id: null, company_id: null };
    save(s);
  },

  async setActiveOrg(orgId: string): Promise<AuthMe> {
    await delay();
    const s = load();
    const org = s.orgs.find((o) => o.id === orgId);
    if (!org) throw new ApiError("You don't have access to that organization.", 403);
    s.active.org_id = orgId;
    s.active.company_id = org.companies[0]?.id ?? null;
    save(s);
    return meFrom(s);
  },

  async setActiveCompany(companyId: string): Promise<AuthMe> {
    await delay();
    const s = load();
    const org = s.orgs.find((o) =>
      o.companies.some((c) => c.id === companyId)
    );
    if (!org) throw new ApiError("You don't have access to that company.", 403);
    s.active.org_id = org.id;
    s.active.company_id = companyId;
    save(s);
    return meFrom(s);
  },

  async createOrg(name: string): Promise<CreateOrgResult> {
    await delay();
    const s = load();
    const org: OrgRef = { id: rid("o"), name, role: "org_admin", companies: [] };
    s.orgs.push(org);
    s.active = { org_id: org.id, company_id: null };
    save(s);
    return { org: { id: org.id, name: org.name }, active: s.active };
  },

  async createCompany(
    orgId: string,
    input: CreateCompanyInput
  ): Promise<AuthMe> {
    await delay();
    const s = load();
    const org = s.orgs.find((o) => o.id === orgId);
    // AC1: the same refusal for an org the caller isn't in
    if (!org || !canAddCompany(org)) refuse(403, "Insufficient permissions");
    const name = input.name.trim();
    const gstin = input.gstin.replace(/\s+/g, "").toUpperCase();
    if (gstin && org.companies.some((c) => c.gstin === gstin))
      refuse(
        409,
        `A company with GSTIN ${gstin} already exists in this organization.`
      );
    const key = name.toLowerCase();
    if (org.companies.some((c) => c.name.trim().toLowerCase() === key))
      refuse(
        409,
        `A company named "${name}" already exists in this organization.`
      );
    const company = {
      id: rid("c"),
      name,
      gstin,
      state_code: gstin ? (stateFromGstin(gstin) ?? "") : (input.state_code ?? ""),
      registration_type:
        input.registration_type ?? (gstin ? "Regular" : "Unregistered"),
      gst_filing_frequency: input.gst_filing_frequency ?? "monthly",
      role: "org_admin" as Role,
    };
    org.companies.push(company);
    s.active = { org_id: org.id, company_id: company.id };
    // creator is listed as a member of the new company
    s.members.push({
      membership_id: rid("m"),
      user: { id: s.user.id, email: s.user.email, name: s.user.name },
      company_id: company.id,
      company_name: company.name,
      role: "org_admin",
      status: "active",
    });
    save(s);
    return meFrom(s);
  },

  async listMembers(orgId: string): Promise<Member[]> {
    await delay(120);
    const s = load();
    void orgId;
    return s.members;
  },

  async invite(orgId: string, input: InviteInput): Promise<Invitation> {
    await delay();
    const s = load();
    const org = s.orgs.find((o) => o.id === orgId);
    const inv: Invitation = {
      id: rid("inv"),
      email: input.email,
      status: "pending",
      expires_at: new Date(Date.now() + 7 * 864e5).toISOString(),
    };
    s.invitations.push(inv);
    // show the invited worker as pending members per granted company
    for (const g of input.roles) {
      const company = org?.companies.find((c) => c.id === g.company_id);
      s.members.push({
        membership_id: rid("m"),
        user: { id: rid("u"), email: input.email, name: input.email.split("@")[0] },
        company_id: g.company_id,
        company_name: company?.name ?? null,
        role: g.role,
        status: "invited",
      });
    }
    save(s);
    return inv;
  },

  async resendInvite(invId: string): Promise<Invitation> {
    await delay();
    const s = load();
    const inv = s.invitations.find((i) => i.id === invId);
    if (!inv) throw new ApiError("Invitation not found.", 404);
    inv.status = "pending";
    inv.expires_at = new Date(Date.now() + 7 * 864e5).toISOString();
    save(s);
    return inv;
  },

  async patchMember(
    orgId: string,
    membershipId: string,
    patch: { role?: Role; company_id?: string; status?: "revoked" }
  ): Promise<Member> {
    await delay();
    const s = load();
    void orgId;
    const m = s.members.find((x) => x.membership_id === membershipId);
    if (!m) throw new ApiError("Member not found.", 404);
    if (patch.role) m.role = patch.role;
    if (patch.company_id) m.company_id = patch.company_id;
    if (patch.status) m.status = patch.status;
    save(s);
    return m;
  },

  async acceptInvite(token: string): Promise<AcceptResult> {
    await delay();
    const s = load();
    if (!token) return { activated: false, reason: "mismatch" };
    // demo: any non-empty token activates all invited members
    s.members.forEach((m) => {
      if (m.status === "invited") m.status = "active";
    });
    s.invitations.forEach((i) => {
      if (i.status === "pending") i.status = "accepted";
    });
    save(s);
    return { activated: true, active: s.active };
  },

  async listDocuments(): Promise<DocumentRow[]> {
    await delay(120);
    return load().documents;
  },

  /** test/demo helper — reset everything */
  reset() {
    save(seed());
  },
};
