/** Storage sizes and limits (plan 0023 AC8). Units are binary: 1 GB = 2^30 bytes. */
export const MIB = 1024 ** 2;
export const GIB = 1024 ** 3;
/** The server's floor for any limit: a guard against typos, not a policy. */
export const MIN_LIMIT_BYTES = 100 * MIB;

export function formatBytes(bytes: number): string {
  const units = ["B", "KB", "MB", "GB", "TB"];
  let v = bytes;
  let i = 0;
  while (v >= 1024 && i < units.length - 1) {
    v /= 1024;
    i++;
  }
  return `${Number(v.toFixed(1))} ${units[i]}`;
}

/** Whole percent of the limit, rounded down; null when there is no limit. */
export const percentUsed = (used: number, limit: number | null) =>
  limit === null ? null : Math.floor((used * 100) / limit);

export const gbText = (bytes: number) => String(Number((bytes / GIB).toFixed(3)));

/** A typed GB value as bytes, or null when it isn't a number at or above the floor. */
export function gbToBytes(text: string): number | null {
  const n = Number(text.trim());
  const bytes = Math.round(n * GIB);
  return text.trim() && Number.isFinite(n) && bytes >= MIN_LIMIT_BYTES ? bytes : null;
}

export const limitReachedMessage = (used: number, limit: number) =>
  `This company has reached its storage limit (${formatBytes(used)} of ${formatBytes(limit)}). Ask your administrator to free space or raise the limit.`;
