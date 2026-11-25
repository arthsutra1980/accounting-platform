"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useRef, useState } from "react";
import { AlertTriangle, CheckCircle2, Loader2 } from "lucide-react";

import { authMock } from "@/lib/api/auth-mock";
import { authMockEnabled, loginUrl } from "@/lib/api/auth";
import * as auth from "@/lib/api/auth";
import type { AcceptReason } from "@/lib/api/auth-types";
import { useAuth } from "@/lib/auth/auth-context";

type View =
  | { kind: "loading" }
  | { kind: "need-signin" }
  | { kind: "accepting" }
  | { kind: "success" }
  | { kind: "error"; reason: AcceptReason };

const REASON_COPY: Record<AcceptReason, { title: string; body: string }> = {
  invalid: {
    title: "This invite link isn't valid",
    body: "The link may be mistyped or incomplete. Ask your administrator to send a fresh invitation.",
  },
  expired: {
    title: "This invite has expired",
    body: "Invite links are valid for 7 days. Ask your administrator to send a new one.",
  },
  used: {
    title: "This invite was already used",
    body: "You may already have access. Try signing in to the app.",
  },
  revoked: {
    title: "This invite was withdrawn",
    body: "Your administrator cancelled this invitation. Contact them if you think this is a mistake.",
  },
  mismatch: {
    title: "This invite is for a different email",
    body: "Sign in with the Google account the invite was sent to, then open the link again.",
  },
};

export default function InviteAcceptPage() {
  return (
    <Suspense fallback={<div className="grid min-h-dvh place-items-center text-sm text-muted">Loading…</div>}>
      <InviteAcceptInner />
    </Suspense>
  );
}

function InviteAcceptInner() {
  const params = useSearchParams();
  const router = useRouter();
  const { isAuthenticated, isLoading, hasActiveOrg, refetchMe } = useAuth();
  const token = params.get("token") ?? "";

  const [view, setView] = useState<View>({ kind: "loading" });
  const attempted = useRef(false);

  const accept = useCallback(async () => {
    setView({ kind: "accepting" });
    try {
      const res = await auth.acceptInvite(token);
      if (res.activated) {
        await refetchMe();
        setView({ kind: "success" });
      } else {
        setView({ kind: "error", reason: res.reason ?? "mismatch" });
      }
    } catch {
      setView({ kind: "error", reason: "mismatch" });
    }
  }, [token, refetchMe]);

  useEffect(() => {
    if (isLoading) return;
    if (!token) {
      setView({ kind: "error", reason: "mismatch" });
      return;
    }
    if (!isAuthenticated) {
      setView({ kind: "need-signin" });
      return;
    }
    if (!attempted.current) {
      attempted.current = true;
      void accept();
    }
  }, [isLoading, isAuthenticated, token, accept]);

  async function signIn() {
    if (authMockEnabled()) {
      authMock.signIn();
      await refetchMe();
    } else {
      window.location.href = loginUrl(
        `/invite/accept?token=${encodeURIComponent(token)}`
      );
    }
  }

  return (
    <div className="grid min-h-dvh place-items-center px-4">
      <div className="w-full max-w-[430px] rounded-[18px] border border-border bg-surface p-8 text-center shadow-[var(--shadow-card)]">
        <div className="mb-5 flex items-center justify-center gap-3">
          <span
            className="grid size-9 place-items-center rounded-[9px] font-display text-[19px] font-semibold text-white"
            style={{ backgroundImage: "linear-gradient(135deg,#b85c38,#d68a5c)" }}
          >
            L
          </span>
          <span className="font-display text-[18px] font-semibold">
            Ledgerline
          </span>
        </div>

        {(view.kind === "loading" || view.kind === "accepting") && (
          <div className="flex flex-col items-center gap-3 py-6 text-muted">
            <Loader2 className="size-6 animate-spin text-brand" />
            <p className="text-sm">
              {view.kind === "accepting"
                ? "Accepting your invitation…"
                : "Checking your invite…"}
            </p>
          </div>
        )}

        {view.kind === "need-signin" && (
          <>
            <h2 className="font-display text-[17px] font-semibold">
              You&apos;ve been invited
            </h2>
            <p className="mb-6 mt-1 text-[13px] text-muted">
              Sign in with Google to accept. Use the same email address the
              invitation was sent to.
            </p>
            <button
              onClick={signIn}
              className="w-full rounded-[10px] bg-brand py-3 text-[14.5px] font-semibold text-brand-fg shadow-[var(--shadow-card)] hover:bg-brand-hover"
            >
              Sign in with Google to accept
            </button>
          </>
        )}

        {view.kind === "success" && (
          <>
            <CheckCircle2 className="mx-auto mb-3 size-10 text-success-fg" />
            <h2 className="font-display text-[17px] font-semibold">
              You&apos;re in
            </h2>
            <p className="mb-6 mt-1 text-[13px] text-muted">
              Your access is active. Head to your workspace to get started.
            </p>
            <button
              onClick={() => router.replace(hasActiveOrg ? "/invoices" : "/onboarding")}
              className="w-full rounded-[10px] bg-brand py-3 text-[14.5px] font-semibold text-brand-fg shadow-[var(--shadow-card)] hover:bg-brand-hover"
            >
              Go to workspace
            </button>
          </>
        )}

        {view.kind === "error" && (
          <>
            <AlertTriangle className="mx-auto mb-3 size-10 text-warning-fg" />
            <h2 className="font-display text-[17px] font-semibold">
              {REASON_COPY[view.reason].title}
            </h2>
            <p className="mb-6 mt-1 text-[13px] text-muted">
              {REASON_COPY[view.reason].body}
            </p>
            <Link
              href="/login"
              className="inline-block w-full rounded-[10px] border border-border bg-surface py-3 text-[14px] font-semibold text-fg hover:bg-surface-2"
            >
              Go to sign in
            </Link>
          </>
        )}
      </div>
    </div>
  );
}
