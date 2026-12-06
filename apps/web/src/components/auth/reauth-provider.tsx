"use client";

import { type FormEvent, type ReactNode, createContext, useCallback, useContext, useRef, useState } from "react";

import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";

/** Ask for a fresh 6-digit code; resolves to null if you cancel. */
export type AskCode = (why: string | null) => Promise<string | null>;

const ReauthContext = createContext<AskCode | null>(null);

export function useAskCode(): AskCode {
  const ask = useContext(ReauthContext);
  if (!ask) throw new Error("useAskCode must be used inside <ReauthProvider>");
  return ask;
}

/**
 * The re-authentication prompt (spec 011). Sensitive actions (re-arm, cap raise, loosening goals,
 * ...) call `askCode`; the request is then retried with the code and the same idempotency key.
 */
export function ReauthProvider({ children }: { children: ReactNode }) {
  const [why, setWhy] = useState<string | null | undefined>(undefined); // undefined = closed
  const resolver = useRef<((code: string | null) => void) | null>(null);

  const ask = useCallback<AskCode>(
    (reason) =>
      new Promise((resolve) => {
        resolver.current = resolve;
        setWhy(reason);
      }),
    [],
  );

  function finish(code: string | null) {
    resolver.current?.(code);
    resolver.current = null;
    setWhy(undefined);
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    finish(String(new FormData(event.currentTarget).get("reauth-code") ?? ""));
  }

  return (
    <ReauthContext value={ask}>
      {children}
      <Dialog open={why !== undefined} onOpenChange={(open) => (open ? null : finish(null))}>
        <DialogContent>
          <form onSubmit={submit} className="flex flex-col gap-4">
            <DialogHeader>
              <DialogTitle>Confirm with your authenticator</DialogTitle>
              <DialogDescription>
                This action can increase risk, so it needs a fresh 6-digit code.
              </DialogDescription>
            </DialogHeader>
            {why ? (
              <p role="alert" className="text-sm text-red-400">
                That code didn&apos;t work. Wait for the next one and try again.
              </p>
            ) : null}
            <div className="flex flex-col gap-2">
              <Label htmlFor="reauth-code">Code</Label>
              <Input
                id="reauth-code"
                name="reauth-code"
                inputMode="numeric"
                autoComplete="one-time-code"
                pattern="\d{6}"
                maxLength={6}
                required
                autoFocus
              />
            </div>
            <DialogFooter>
              <Button type="button" variant="ghost" onClick={() => finish(null)}>
                Cancel
              </Button>
              <Button type="submit">Confirm</Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>
    </ReauthContext>
  );
}
