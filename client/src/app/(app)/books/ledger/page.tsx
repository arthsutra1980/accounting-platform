import { redirect } from "next/navigation";

/** The statement moved to Masters (plan 0015 B6); old links keep their query. */
export default async function OldLedgerPage({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const q = new URLSearchParams();
  for (const [key, value] of Object.entries(await searchParams))
    for (const v of [value ?? []].flat()) q.append(key, v);
  const qs = q.toString();
  redirect(qs ? `/masters/ledger?${qs}` : "/masters/ledger");
}
