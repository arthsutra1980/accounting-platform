"use client";

/**
 * Cookie-session auth (ADR-0015, supersedes the ADR-0008 sessionStorage stub).
 *
 * The session lives in an httpOnly cookie set by the backend after Google
 * sign-in; this context just bootstraps from `GET /auth/me` and exposes the
 * user, their orgs/companies, the active context, and switch/logout actions.
 * No credentials are held in JS — a page refresh re-reads the cookie session.
 */
import {
  createContext,
  useCallback,
  useContext,
  useMemo,
} from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";

import { ApiError } from "@/lib/api";
import * as auth from "@/lib/api/auth";
import { ADMIN_ROLES } from "@/lib/api/auth-types";
import type {
  AuthMe,
  CompanyRef,
  OrgRef,
  SessionUser,
} from "@/lib/api/auth-types";

const ME_KEY = ["auth", "me"] as const;

interface AuthContextValue {
  user: SessionUser | null;
  me: AuthMe | null;
  isAuthenticated: boolean;
  isLoading: boolean;
  /** true once the user belongs to at least one org (past onboarding) */
  hasActiveOrg: boolean;
  orgs: OrgRef[];
  activeOrg: OrgRef | null;
  activeCompany: CompanyRef | null;
  /** admin over the active org (can open Users & access) */
  isAdmin: boolean;
  refetchMe: () => Promise<void>;
  logout: () => Promise<void>;
  switchOrg: (orgId: string) => Promise<void>;
  switchCompany: (companyId: string) => Promise<void>;
}

const AuthContext = createContext<AuthContextValue | null>(null);

/** /auth/me, treating 401 as "not signed in" (not an error toast). */
async function fetchMe(): Promise<AuthMe | null> {
  try {
    return await auth.getMe();
  } catch (err) {
    if (err instanceof ApiError && err.status === 401) return null;
    throw err;
  }
}

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const qc = useQueryClient();

  const { data: me, isPending } = useQuery({
    queryKey: ME_KEY,
    queryFn: fetchMe,
    retry: false,
    staleTime: 60_000,
  });

  const setMe = useCallback(
    (next: AuthMe) => qc.setQueryData(ME_KEY, next),
    [qc]
  );

  const refetchMe = useCallback(async () => {
    await qc.invalidateQueries({ queryKey: ME_KEY });
  }, [qc]);

  const logout = useCallback(async () => {
    await auth.logout();
    qc.setQueryData(ME_KEY, null);
    // drop any tenant-scoped data from the previous session
    qc.removeQueries({ queryKey: ["clients"] });
    qc.removeQueries({ queryKey: ["config"] });
    qc.removeQueries({ queryKey: ["documents"] });
    qc.removeQueries({ queryKey: ["books"] });
    qc.removeQueries({ queryKey: ["admin"] });
    qc.removeQueries({ queryKey: ["company-storage"] });
  }, [qc]);

  // Mark the inbox queries stale without refetching: the screen still shows the
  // old company at this point, and asking for its document now 404s (D-013).
  // The new company's queries fetch when the screen moves to them.
  const staleDocuments = useCallback(
    () =>
      qc.invalidateQueries({ queryKey: ["documents"], refetchType: "none" }),
    [qc]
  );

  const switchOrg = useCallback(
    async (orgId: string) => {
      setMe(await auth.setActiveOrg(orgId));
      await staleDocuments();
    },
    [staleDocuments, setMe]
  );

  const switchCompany = useCallback(
    async (companyId: string) => {
      setMe(await auth.setActiveCompany(companyId));
      await staleDocuments();
    },
    [staleDocuments, setMe]
  );

  const value = useMemo<AuthContextValue>(() => {
    const orgs = me?.orgs ?? [];
    const activeOrg =
      orgs.find((o) => o.id === me?.active.org_id) ?? null;
    const activeCompany =
      activeOrg?.companies.find((c) => c.id === me?.active.company_id) ?? null;
    const isAdmin =
      !!activeOrg?.role && ADMIN_ROLES.includes(activeOrg.role);

    return {
      user: me?.user ?? null,
      me: me ?? null,
      isAuthenticated: !!me,
      isLoading: isPending,
      hasActiveOrg: orgs.length > 0,
      orgs,
      activeOrg,
      activeCompany,
      isAdmin,
      refetchMe,
      logout,
      switchOrg,
      switchCompany,
    };
  }, [me, isPending, refetchMe, logout, switchOrg, switchCompany]);

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used within <AuthProvider>");
  return ctx;
}
