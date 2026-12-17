/**
 * Plan 0023 AC2/AC7: a 401 that says the account or the org is suspended goes
 * to the blocked login page, not the generic session-expired path. Only the
 * opaque notice token travels in the URL; the reason never does.
 */
const ERROR_BY_CODE: Record<string, "suspended" | "org_suspended"> = {
  account_suspended: "suspended",
  org_suspended: "org_suspended",
};

/** The blocked login URL for this answer, or null when it isn't a suspension. */
export function suspensionLoginUrl(status: number, detail: unknown): string | null {
  if (status !== 401 || !detail || typeof detail !== "object") return null;
  const { code, notice } = detail as { code?: unknown; notice?: unknown };
  const error = typeof code === "string" ? ERROR_BY_CODE[code] : undefined;
  if (!error) return null;
  const params = new URLSearchParams({ error });
  if (typeof notice === "string" && notice) params.set("notice", notice);
  return `/login?${params}`;
}

export function redirectIfSuspended(status: number, detail: unknown): void {
  const url = suspensionLoginUrl(status, detail);
  // a full load: nothing cached from the old session survives
  if (url && typeof window !== "undefined") window.location.assign(url);
}
