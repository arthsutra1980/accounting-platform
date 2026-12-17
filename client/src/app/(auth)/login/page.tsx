"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";

import { authMock } from "@/lib/api/auth-mock";
import { authMockEnabled, loginUrl } from "@/lib/api/auth";
import { useAuth } from "@/lib/auth/auth-context";
import { BlockedNotice, isBlockedCode } from "@/components/auth/blocked-notice";

/** Messages for the backend callback's /login?error=… codes. */
const SIGN_IN_ERRORS: Record<string, string> = {
  expired: "That sign-in expired or was already used. Please sign in again.",
  cancelled: "Sign-in was cancelled. Try again when you're ready.",
  failed: "Google sign-in didn't complete. Please try again.",
};

/** Google icon (official brand mark, inline SVG). */
function GoogleMark() {
  return (
    <svg viewBox="0 0 18 18" className="size-[18px]" aria-hidden>
      <path
        fill="#4285F4"
        d="M17.64 9.2c0-.64-.06-1.25-.16-1.84H9v3.48h4.84a4.14 4.14 0 0 1-1.8 2.72v2.26h2.92c1.7-1.57 2.68-3.88 2.68-6.62z"
      />
      <path
        fill="#34A853"
        d="M9 18c2.43 0 4.47-.8 5.96-2.18l-2.92-2.26c-.8.54-1.84.86-3.04.86-2.34 0-4.32-1.58-5.03-3.7H.96v2.33A9 9 0 0 0 9 18z"
      />
      <path
        fill="#FBBC05"
        d="M3.97 10.72a5.4 5.4 0 0 1 0-3.44V4.95H.96a9 9 0 0 0 0 8.1l3.01-2.33z"
      />
      <path
        fill="#EA4335"
        d="M9 3.58c1.32 0 2.5.46 3.44 1.35l2.58-2.58C13.47.9 11.43 0 9 0A9 9 0 0 0 .96 4.95l3.01 2.33C4.68 5.16 6.66 3.58 9 3.58z"
      />
    </svg>
  );
}

export default function LoginPage() {
  return (
    <Suspense fallback={<div className="grid min-h-dvh place-items-center text-sm text-muted">Loading…</div>}>
      <LoginInner />
    </Suspense>
  );
}

function LoginInner() {
  const { user, isAuthenticated, isLoading, hasActiveOrg, refetchMe } = useAuth();
  const platformAdmin = !!user?.is_platform_admin;
  const router = useRouter();
  const params = useSearchParams();
  const [signingIn, setSigningIn] = useState(false);

  const returnTo = params.get("returnTo") ?? undefined;
  const errorCode = params.get("error");
  const blocked = isBlockedCode(errorCode) ? errorCode : null;
  const signInError = errorCode && !blocked
    ? SIGN_IN_ERRORS[errorCode] ?? SIGN_IN_ERRORS.failed
    : null;

  // once authenticated, route to the app; with no org yet, onboarding, or
  // /admin for a platform admin (plan 0023 AC2a)
  useEffect(() => {
    if (isLoading || !isAuthenticated) return;
    router.replace(
      hasActiveOrg ? returnTo ?? "/invoices" : platformAdmin ? "/admin" : "/onboarding"
    );
  }, [isLoading, isAuthenticated, hasActiveOrg, platformAdmin, returnTo, router]);

  async function signIn() {
    setSigningIn(true);
    if (authMockEnabled()) {
      // dev: simulate the Google round-trip, then bootstrap from /auth/me
      authMock.signIn();
      await refetchMe();
      setSigningIn(false);
    } else {
      // real: hand off to the backend-mediated OAuth flow
      window.location.href = loginUrl(returnTo);
    }
  }

  return (
    <div className="grid min-h-dvh place-items-center px-4">
      <div className="w-full max-w-[430px] rounded-[18px] border border-border bg-surface p-8 shadow-[var(--shadow-card)]">
        <div className="mb-6 flex items-center gap-3">
          <span
            className="grid size-9 place-items-center rounded-[9px] font-display text-[19px] font-semibold text-white shadow-[var(--shadow-card)]"
            style={{ backgroundImage: "linear-gradient(135deg,#b85c38,#d68a5c)" }}
          >
            L
          </span>
          <span>
            <span className="block font-display text-[18px] font-semibold leading-tight">
              Ledgerline
            </span>
            <span className="block text-[11.5px] text-muted">
              Accounting &amp; GST, read by AI
            </span>
          </span>
        </div>

        <h2 className="mb-1 font-display text-[18px] font-semibold">Sign in</h2>
        <p className="mb-6 text-[13px] text-muted">
          One login for CA firms and businesses. We use your Google account —
          no separate password to remember.
        </p>

        {blocked && (
          <BlockedNotice code={blocked} token={params.get("notice")} />
        )}

        {signInError && (
          <p
            role="alert"
            className="mb-4 rounded-[10px] bg-danger-bg px-3 py-2 text-[13px] text-danger-fg"
          >
            {signInError}
          </p>
        )}

        <button
          type="button"
          onClick={signIn}
          disabled={signingIn || isLoading}
          className="flex w-full items-center justify-center gap-3 rounded-[10px] border border-border bg-surface py-3 text-[14.5px] font-semibold text-fg shadow-[var(--shadow-card)] transition-colors hover:bg-surface-2 disabled:opacity-60"
        >
          <GoogleMark />
          {signingIn ? "Signing in…" : "Sign in with Google"}
        </button>

        <p className="mt-5 border-t border-dashed border-border pt-4 text-center text-[12.5px] text-muted">
          New here? Signing in creates your account. You can set up an
          organization next, or accept a team invite.
        </p>

        {authMockEnabled() && (
          <p className="mt-4 rounded-lg bg-brand-tint px-3 py-2 text-center text-[11.5px] text-muted">
            Dev preview — Google sign-in is mocked locally. No real account is
            used.
          </p>
        )}
      </div>
    </div>
  );
}
