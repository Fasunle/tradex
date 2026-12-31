import type { ReactNode } from "react";

/** A titled block of a page. */
export function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="flex flex-col gap-3">
      <h2 className="text-sm font-medium text-zinc-300">{title}</h2>
      {children}
    </section>
  );
}

/** What failed to load and why (the API's own message). */
export function Failed({ what, detail }: { what: string; detail: string }) {
  return (
    <p className="text-sm text-red-400">
      Couldn&apos;t load {what}: {detail}
    </p>
  );
}
