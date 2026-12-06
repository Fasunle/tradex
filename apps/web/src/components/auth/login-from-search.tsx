import { LoginForm } from "./login-form";

export type SearchParams = Promise<Record<string, string | string[] | undefined>>;

/** Async server component: the login form with the `next` path from the URL. */
export async function LoginFromSearch({ searchParams }: { searchParams: SearchParams }) {
  const next = (await searchParams).next;
  return <LoginForm next={typeof next === "string" ? next : null} />;
}
