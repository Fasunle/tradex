"use client";

import type { TradexClient } from "@tradex/api-client";
import { useRouter } from "next/navigation";
import { type FormEvent, useState } from "react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { browserApi } from "@/lib/commands";
import { safeNext } from "@/lib/redirect";

const MESSAGES: Record<number, string> = {
  401: "Wrong username, password or code.",
  423: "Too many failed attempts: the account is locked for up to 15 minutes.",
  429: "Too many attempts from here. Wait a minute and try again.",
  503: "Sign-in isn't configured on the server (TRADEX_TOTP_KEY / TRADEX_SESSION_SECRET).",
};

interface LoginFormProps {
  next?: string | null;
  api?: TradexClient;
}

/** Password + 6-digit authenticator code. The code is never stored. */
export function LoginForm({ next, api }: LoginFormProps) {
  const router = useRouter();
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    setBusy(true);
    setError(null);
    const { response } = await (api ?? browserApi()).POST("/auth/login", {
      body: {
        username: String(form.get("username") ?? ""),
        password: String(form.get("password") ?? ""),
        code: String(form.get("code") ?? ""),
      },
    });
    setBusy(false);
    if (response.ok) {
      router.replace(safeNext(next));
      router.refresh();
      return;
    }
    setError(MESSAGES[response.status] ?? "Couldn't sign in. Check the fields and try again.");
  }

  return (
    <form onSubmit={submit} className="flex flex-col gap-4" aria-describedby={error ? "login-error" : undefined}>
      <div className="flex flex-col gap-2">
        <Label htmlFor="username">Username</Label>
        <Input id="username" name="username" autoComplete="username" required maxLength={64} />
      </div>
      <div className="flex flex-col gap-2">
        <Label htmlFor="password">Password</Label>
        <Input id="password" name="password" type="password" autoComplete="current-password" required />
      </div>
      <div className="flex flex-col gap-2">
        <Label htmlFor="code">Authenticator code</Label>
        <Input
          id="code"
          name="code"
          inputMode="numeric"
          autoComplete="one-time-code"
          pattern="\d{6}"
          maxLength={6}
          required
        />
      </div>
      {error ? (
        <p id="login-error" role="alert" className="text-sm text-red-400">
          {error}
        </p>
      ) : null}
      <Button type="submit" disabled={busy}>
        {busy ? "Signing in…" : "Sign in"}
      </Button>
    </form>
  );
}
