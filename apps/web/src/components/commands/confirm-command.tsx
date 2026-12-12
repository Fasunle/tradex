"use client";

import type { CommandHeaders, Sent, TradexClient } from "@tradex/api-client";
import { useState } from "react";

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
import type { Command, WaitOptions } from "@/lib/commands";

import { CommandStatus, type Labels, useCommand } from "./use-command";

type Variant = "default" | "destructive" | "outline" | "ghost";

export interface ConfirmCommandProps {
  label: string; // the button
  title: string;
  description: string;
  confirmLabel: string;
  labels: Labels;
  /** Ask for a reason in the dialog; `required` disables Confirm until there is one. */
  reason?: { label: string; required: boolean } | undefined;
  /** Text you must type exactly (e.g. the bot's name) before Confirm is enabled. */
  mustType?: string | undefined;
  /** Called after the command finished successfully (e.g. leave a page that no longer exists). */
  onDone?: (() => void) | undefined;
  send: (client: TradexClient, headers: CommandHeaders, reason: string) => Promise<Sent<Command>>;
  variant?: Variant;
  size?: "sm" | "default";
  disabled?: boolean;
  api?: TradexClient | undefined;
  wait?: WaitOptions | undefined;
}

/** A command that needs a second click (and maybe a reason) before it is sent. */
export function ConfirmCommand(props: ConfirmCommandProps) {
  const { label, title, description, confirmLabel, labels, reason, mustType, send, variant = "outline", size = "sm" } = props;
  const { phase, busy, run } = useCommand({ api: props.api, wait: props.wait });
  const [open, setOpen] = useState(false);
  const [text, setText] = useState("");
  const [typed, setTyped] = useState("");
  const missing = (reason?.required === true && text.trim() === "") || (mustType !== undefined && typed !== mustType);

  async function confirm() {
    setOpen(false);
    const ok = await run((client, headers) => send(client, headers, text.trim()), labels);
    setText("");
    setTyped("");
    if (ok) props.onDone?.();
  }

  return (
    <div className="flex flex-wrap items-center gap-2">
      <Button variant={variant} size={size} disabled={busy || props.disabled} onClick={() => setOpen(true)}>
        {label}
      </Button>
      <CommandStatus phase={phase} />
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>{title}</DialogTitle>
            <DialogDescription>{description}</DialogDescription>
          </DialogHeader>
          {reason ? (
            <div className="flex flex-col gap-2">
              <Label htmlFor="command-reason">{reason.label}</Label>
              <Input id="command-reason" maxLength={200} value={text} onChange={(e) => setText(e.target.value)} />
            </div>
          ) : null}
          {mustType !== undefined ? (
            <div className="flex flex-col gap-2">
              <Label htmlFor="command-must-type">
                Type <span className="font-mono">{mustType}</span> to confirm
              </Label>
              <Input id="command-must-type" autoComplete="off" value={typed} onChange={(e) => setTyped(e.target.value)} />
            </div>
          ) : null}
          <DialogFooter>
            <Button variant="ghost" onClick={() => setOpen(false)}>
              Cancel
            </Button>
            <Button variant={variant === "destructive" ? "destructive" : "default"} disabled={missing} onClick={confirm}>
              {confirmLabel}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
