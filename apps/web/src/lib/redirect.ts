/**
 * Where to go after login. Only same-site paths are accepted, so a crafted
 * `/login?next=https://evil.example` link can't send you to another site (open redirect).
 */
export function safeNext(next: string | null | undefined): string {
  if (!next || !next.startsWith("/") || next.startsWith("//") || next.includes("\\")) return "/";
  if (next === "/login" || next.startsWith("/login?") || next.startsWith("/login/")) return "/";
  return next;
}
