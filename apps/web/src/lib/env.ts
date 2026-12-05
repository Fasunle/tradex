/** Server-side configuration. Read once, validated, never sent to the browser. */
const DEFAULT_API_URL = "http://127.0.0.1:8000";

export function apiBaseUrl(env: Record<string, string | undefined> = process.env): string {
  const url = env.TRADEX_API_URL?.trim() || DEFAULT_API_URL;
  if (!/^https?:\/\//.test(url)) {
    throw new Error(`TRADEX_API_URL must start with http:// or https:// (got "${url}")`);
  }
  return url;
}
