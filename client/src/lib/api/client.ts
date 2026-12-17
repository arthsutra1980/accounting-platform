import { ApiError, friendlyMessage } from "./errors";
import { redirectIfSuspended } from "./suspension";

// Behind the same-site proxy (API_PROXY_TARGET, next.config.ts) every call is
// a relative /api URL on this site; otherwise it goes straight to the API.
const API_BASE = process.env.NEXT_PUBLIC_API_PROXY
  ? ""
  : (process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000").replace(/\/$/, "");

const JSON_HEADERS = { "Content-Type": "application/json" };

/**
 * Cookie-session auth (ADR-0015): the opaque session id lives in an httpOnly
 * cookie, so every request must send credentials, including cross-origin to the
 * API dev origin. CORS on the backend allows credentials for the client origin.
 */
const CREDENTIALS: RequestCredentials = "include";

async function readDetail(res: Response): Promise<unknown> {
  try {
    const body = await res.clone().json();
    return body?.detail;
  } catch {
    /* not JSON — nothing to surface */
  }
  return undefined;
}

async function raiseFor(
  res: Response,
  method: string,
  path: string,
  expected: number[] = []
): Promise<never> {
  const detail = await readDetail(res);
  redirectIfSuspended(res.status, detail);
  const text = typeof detail === "string" ? detail : undefined;
  // developers see the real status + detail; users never do. A refusal the
  // caller handles isn't logged: console.error would raise the Next dev
  // overlay's "Issue" badge for what is a normal answer.
  if (!expected.includes(res.status))
    console.error(`[api] ${method} ${path} → ${res.status}`, detail ?? "");
  throw new ApiError(friendlyMessage(res.status, text), res.status, detail);
}

/**
 * Fetch JSON, mapping any failure to a sanitized ApiError. `expected` statuses
 * still throw, but aren't logged: the caller handles them as a normal answer
 * (e.g. a mapped refusal shown in the UI).
 */
export async function apiFetch<T>(
  path: string,
  init?: RequestInit,
  expected?: number[]
): Promise<T> {
  const method = init?.method ?? "GET";
  let res: Response;
  try {
    res = await fetch(`${API_BASE}${path}`, { credentials: CREDENTIALS, ...init });
  } catch (err) {
    console.error(`[api] ${method} ${path} → network error`, err);
    throw new ApiError(friendlyMessage(0), 0);
  }
  if (!res.ok) await raiseFor(res, method, path, expected);
  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
}

/** POST a JSON body. */
export function apiPost<T>(
  path: string,
  body: unknown,
  expected?: number[]
): Promise<T> {
  return apiFetch<T>(
    path,
    { method: "POST", headers: JSON_HEADERS, body: JSON.stringify(body) },
    expected
  );
}

/** Download a file (export endpoints). Returns the blob + server filename. */
export async function apiDownload(
  path: string,
  body: unknown
): Promise<{ blob: Blob; filename: string }> {
  let res: Response;
  try {
    res = await fetch(`${API_BASE}${path}`, {
      method: "POST",
      headers: JSON_HEADERS,
      credentials: CREDENTIALS,
      body: JSON.stringify(body),
    });
  } catch (err) {
    console.error(`[api] POST ${path} → network error`, err);
    throw new ApiError(friendlyMessage(0), 0);
  }
  if (!res.ok) await raiseFor(res, "POST", path);
  const cd = res.headers.get("Content-Disposition") ?? "";
  const match = cd.match(/filename="(.+?)"/);
  const filename = match ? match[1] : "download";
  return { blob: await res.blob(), filename };
}

/** Multipart upload (extract / gstr2a import). */
export async function apiUpload<T>(
  path: string,
  files: File[],
  expected?: number[]
): Promise<T> {
  const fd = new FormData();
  files.forEach((f) => fd.append("files", f));
  let res: Response;
  try {
    res = await fetch(`${API_BASE}${path}`, {
      method: "POST",
      body: fd,
      credentials: CREDENTIALS,
    });
  } catch (err) {
    console.error(`[api] POST ${path} → network error`, err);
    throw new ApiError(friendlyMessage(0), 0);
  }
  if (!res.ok) await raiseFor(res, "POST", path, expected);
  return (await res.json()) as T;
}

export { API_BASE };
