import Link from "next/link";

import { Failed } from "@/components/layout/section";
import { loadAudit } from "@/lib/server-api";

import { VerifyChain } from "./audit";

/** `?before=` from the URL: a positive whole number, else the newest page. */
export function pageCursor(value: string | string[] | undefined): number | undefined {
  const raw = Array.isArray(value) ? value[0] : value;
  return raw && /^\d{1,12}$/.test(raw) && Number(raw) > 0 ? Number(raw) : undefined;
}

/** Async server component: newest audit entries first; payloads shown as plain JSON text. */
export async function AuditLog({ before, load = loadAudit }: { before?: number | undefined; load?: typeof loadAudit }) {
  const result = await load(before);
  if (!result.ok) return <Failed what="the audit log" detail={result.detail} />;
  const entries = result.data;
  const last = entries.at(-1);
  return (
    <div className="flex flex-col gap-4">
      <VerifyChain />
      {entries.length === 0 ? (
        <p className="text-sm text-zinc-400">{before ? "No older entries." : "Nothing audited yet."}</p>
      ) : (
        <ol className="flex flex-col gap-2 text-sm">
          {entries.map((e) => (
            <li key={e.id} className="rounded-md border border-zinc-800 p-3">
              <div className="flex flex-wrap gap-x-3">
                <span className="tabular-nums text-zinc-500">#{e.id}</span>
                <time dateTime={e.occurred_at} className="tabular-nums text-zinc-400">
                  {e.occurred_at.slice(0, 19).replace("T", " ")}
                </time>
                <span className="font-medium">{e.action}</span>
                <span className="text-zinc-400">by {e.actor}</span>
                <span className="font-mono text-xs text-zinc-600" title={e.hash}>
                  {e.hash.slice(0, 12)}
                </span>
              </div>
              <details className="mt-1">
                <summary className="cursor-pointer text-xs text-zinc-500">Details</summary>
                <pre className="mt-2 overflow-x-auto text-xs text-zinc-300">{JSON.stringify(e.payload, null, 2)}</pre>
              </details>
            </li>
          ))}
        </ol>
      )}
      <nav className="flex gap-4 text-sm">
        {before ? (
          <Link href="/audit" className="underline underline-offset-4">
            Newest
          </Link>
        ) : null}
        {last && entries.length >= 50 ? (
          <Link href={`/audit?before=${last.id}`} className="underline underline-offset-4">
            Older
          </Link>
        ) : null}
      </nav>
    </div>
  );
}

/** Async server component: the page's search params into `AuditLog`. */
export async function AuditFromSearch({ searchParams }: { searchParams: Promise<Record<string, string | string[] | undefined>> }) {
  const params = await searchParams;
  return <AuditLog before={pageCursor(params.before)} />;
}
