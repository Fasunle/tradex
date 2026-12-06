import type { Report } from "@/lib/server-api";

/**
 * A research report, rendered as plain text. Report text and sources come from Claude and the
 * web, so nothing is ever rendered as HTML, and only http(s) links become links.
 */
type Json = Record<string, unknown>;

function text(value: unknown): string {
  return typeof value === "string" ? value : "";
}

function list(value: unknown): Json[] {
  return Array.isArray(value) ? value.filter((v): v is Json => typeof v === "object" && v !== null) : [];
}

export function safeHref(url: unknown): string | null {
  if (typeof url !== "string") return null;
  try {
    const parsed = new URL(url);
    return parsed.protocol === "http:" || parsed.protocol === "https:" ? parsed.href : null;
  } catch {
    return null;
  }
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="flex flex-col gap-1">
      <h3 className="text-sm font-medium text-zinc-300">{title}</h3>
      {children}
    </section>
  );
}

export function Thesis({ report }: { report: Report }) {
  const r = report.report as Json;
  const risks = list(r.risks);
  const catalysts = list(r.catalysts);
  const flags = Array.isArray(r.red_flags) ? r.red_flags.filter((f): f is string => typeof f === "string") : [];
  return (
    <article className="flex flex-col gap-5 text-sm leading-relaxed text-zinc-200">
      <p className="text-zinc-400">
        {report.verdict.toUpperCase()} · conviction {report.conviction}/5 · {report.horizon_days}-day horizon ·{" "}
        {report.model} · {new Date(report.as_of).toUTCString()}
        {report.unverified_sources > 0 ? ` · ${report.unverified_sources} unverified source(s)` : ""}
      </p>
      <Section title="Thesis">
        <p className="whitespace-pre-line">{text(r.thesis)}</p>
      </Section>
      <div className="grid gap-5 md:grid-cols-2">
        <Section title="Bull case">
          <p className="whitespace-pre-line">{text(r.bull_case)}</p>
        </Section>
        <Section title="Bear case">
          <p className="whitespace-pre-line">{text(r.bear_case)}</p>
        </Section>
      </div>
      {risks.length ? (
        <Section title="Risks">
          <ul className="list-disc pl-5">
            {risks.map((x, i) => (
              <li key={i}>
                {text(x.risk)} <span className="text-zinc-500">({text(x.severity)})</span>
              </li>
            ))}
          </ul>
        </Section>
      ) : null}
      {catalysts.length ? (
        <Section title="Catalysts">
          <ul className="list-disc pl-5">
            {catalysts.map((x, i) => (
              <li key={i}>
                {text(x.event)} <span className="text-zinc-500">({text(x.date)}, {text(x.impact)})</span>
              </li>
            ))}
          </ul>
        </Section>
      ) : null}
      {flags.length ? (
        <Section title="Red flags">
          <ul className="list-disc pl-5">
            {flags.map((f, i) => (
              <li key={i}>{f}</li>
            ))}
          </ul>
        </Section>
      ) : null}
      <Section title="What would prove it wrong">
        <p>{text(r.invalidation)}</p>
      </Section>
      <Section title="Sources">
        <ol className="list-decimal pl-5">
          {list(r.sources).map((s, i) => {
            const href = safeHref(s.url);
            return (
              <li key={i}>
                {href ? (
                  <a href={href} target="_blank" rel="noopener noreferrer" className="underline underline-offset-4">
                    {text(s.title)}
                  </a>
                ) : (
                  <span>{text(s.title)} (link removed)</span>
                )}{" "}
                <span className="text-zinc-500">{text(s.published)}</span>
              </li>
            );
          })}
        </ol>
      </Section>
    </article>
  );
}
