"use client";

import { type TradexClient, type components, errorDetail, withReauth } from "@tradex/api-client";
import { useEffect, useState } from "react";

import { useAskCode } from "@/components/auth/reauth-provider";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { browserApi } from "@/lib/commands";
import { formatMoney, formatPct, percentToRatio, ratioToPercent } from "@/lib/format";
import type { Goals } from "@/lib/server-api";

type Limits = components["schemas"]["LimitsOut"];
type Feasibility = components["schemas"]["FeasibilityOut"];
type Level = Goals["risk_level"];

const LEVELS: Level[] = ["conservative", "moderate", "aggressive"];
const STEPS = ["Capital", "Target", "Risk", "Review"] as const;
const MAX_DRAWDOWN_PCT = 37.5; // tradex_api.routers.goals.MAX_DRAWDOWN_CAP

export interface Draft {
  starting_capital: string;
  monthly_contribution: string;
  target_pct: string;
  horizon_years: string;
  drawdown_pct: string;
  risk_level: Level;
}

export function draftFrom(goals: Goals): Draft {
  return {
    starting_capital: goals.starting_capital ?? "",
    monthly_contribution: goals.monthly_contribution ?? "",
    target_pct: ratioToPercent(goals.target_annual_return),
    horizon_years: goals.horizon_years ?? "",
    drawdown_pct: ratioToPercent(goals.max_drawdown),
    risk_level: goals.risk_level,
  };
}

const MONEY = /^\d{1,10}(\.\d{1,2})?$/;
const NUMBER = /^\d{1,4}(\.\d{1,4})?$/;

/** What's wrong with a step, or null. The API checks everything again. */
export function problem(step: number, d: Draft): string | null {
  if (step === 0) {
    if (!MONEY.test(d.starting_capital) || Number(d.starting_capital) <= 0) return "Enter your starting capital.";
    if (d.monthly_contribution && !MONEY.test(d.monthly_contribution)) return "The contribution must be an amount.";
  }
  if (step === 1) {
    if (!NUMBER.test(d.target_pct) || Number(d.target_pct) > 200) return "Target: 0–200% a year.";
    const h = Number(d.horizon_years);
    if (!/^\d{1,2}(\.\d)?$/.test(d.horizon_years) || h <= 0 || h > 15) return "Horizon: up to 15 years.";
  }
  if (step === 2) {
    const dd = Number(d.drawdown_pct);
    if (!NUMBER.test(d.drawdown_pct) || dd <= 1 || dd > MAX_DRAWDOWN_PCT) {
      return `Max drawdown: more than 1% and at most ${MAX_DRAWDOWN_PCT}%.`;
    }
  }
  return null;
}

function Field({ id, label, hint, ...props }: { id: string; label: string; hint?: string } & React.ComponentProps<typeof Input>) {
  return (
    <div className="flex flex-col gap-2">
      <Label htmlFor={id}>{label}</Label>
      <Input id={id} inputMode="decimal" {...props} />
      {hint ? <p className="text-xs text-zinc-500">{hint}</p> : null}
    </div>
  );
}

interface WizardProps {
  initial: Goals;
  api?: TradexClient;
}

/** Goal & risk wizard (doc 04 §1) with the feasibility check before saving. */
export function GoalWizard({ initial, api }: WizardProps) {
  const askCode = useAskCode();
  const client = () => api ?? browserApi();
  const [step, setStep] = useState(0);
  const [draft, setDraft] = useState<Draft>(() => draftFrom(initial));
  const [limits, setLimits] = useState<Limits[] | null>(null);
  const [estimate, setEstimate] = useState<Feasibility | null>(null);
  const [estimateError, setEstimateError] = useState<string | null>(null);
  const [acknowledged, setAcknowledged] = useState(false);
  const [result, setResult] = useState<{ ok: boolean; text: string } | null>(null);
  const [error, setError] = useState<string | null>(null);

  const drawdown = percentToRatio(draft.drawdown_pct);
  const target = percentToRatio(draft.target_pct);

  useEffect(() => {
    if (step !== 2 || !drawdown || problem(2, draft)) return;
    let live = true;
    void client()
      .GET("/goals/limits", { params: { query: { max_drawdown: drawdown } } })
      .then(({ data }) => live && setLimits(data ?? null));
    return () => {
      live = false;
    };
  }, [step, drawdown]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (step !== 3 || !drawdown || !target) return;
    let live = true;
    void client()
      .POST("/goals/feasibility", {
        body: { target_annual_return: target, horizon_years: draft.horizon_years, max_drawdown: drawdown },
      })
      .then(({ data, error: e }) => {
        if (!live) return;
        if (data) setEstimate(data);
        else setEstimateError(e === undefined ? "no estimate available" : errorDetail(e));
      });
    return () => {
      live = false;
    };
  }, [step]); // eslint-disable-line react-hooks/exhaustive-deps

  function set<K extends keyof Draft>(key: K, value: Draft[K]) {
    setDraft((d) => ({ ...d, [key]: value }));
    setResult(null);
  }

  function next() {
    const p = problem(step, draft);
    setError(p);
    if (p) return;
    if (step + 1 === STEPS.length - 1) {
      setEstimate(null); // a fresh estimate for the values you just entered
      setEstimateError(null);
    }
    setStep((s) => s + 1);
  }

  async function save() {
    setResult(null);
    const body = {
      risk_level: draft.risk_level,
      max_drawdown: drawdown ?? "",
      goal: initial.goal ?? "",
      starting_capital: draft.starting_capital,
      monthly_contribution: draft.monthly_contribution || "0",
      target_annual_return: target ?? "",
      horizon_years: draft.horizon_years,
      acknowledge_unrealistic: acknowledged,
    };
    const out = await withReauth((headers) => client().PUT("/goals", { body, headers }), { askCode });
    if (out.ok) setResult({ ok: true, text: "Saved. Your goals apply the next time the engine starts." });
    else setResult({ ok: false, text: out.cancelled ? "Not saved: cancelled." : `Not saved: ${out.detail}` });
  }

  const unrealistic = estimate !== null && !estimate.realistic;

  return (
    <div className="flex max-w-2xl flex-col gap-6">
      <ol className="flex gap-2 text-sm" aria-label="Steps">
        {STEPS.map((name, i) => (
          <li key={name} aria-current={i === step ? "step" : undefined} className={i === step ? "font-medium text-zinc-100" : "text-zinc-500"}>
            {i + 1}. {name}
          </li>
        ))}
      </ol>

      {step === 0 ? (
        <div className="flex flex-col gap-4">
          <Field id="starting_capital" label="Starting capital (USD)" value={draft.starting_capital} onChange={(e) => set("starting_capital", e.target.value)} />
          <Field id="monthly_contribution" label="Monthly contribution (USD, optional)" value={draft.monthly_contribution} onChange={(e) => set("monthly_contribution", e.target.value)} />
        </div>
      ) : null}

      {step === 1 ? (
        <div className="flex flex-col gap-4">
          <Field id="target_pct" label="Target annual return (%)" value={draft.target_pct} onChange={(e) => set("target_pct", e.target.value)} hint="Realistic for a moderate profile is usually in the low teens." />
          <Field id="horizon_years" label="Horizon (years)" value={draft.horizon_years} onChange={(e) => set("horizon_years", e.target.value)} />
        </div>
      ) : null}

      {step === 2 ? (
        <div className="flex flex-col gap-4">
          <Field
            id="drawdown_pct"
            label="Max drawdown you can stomach (%)"
            value={draft.drawdown_pct}
            onChange={(e) => set("drawdown_pct", e.target.value)}
            hint={`The kill switch fires at 80% of this, never above the 30% hard cap (so above ${MAX_DRAWDOWN_PCT}% changes nothing).`}
          />
          <fieldset className="flex flex-col gap-2">
            <legend className="mb-2 text-sm font-medium">Risk level</legend>
            {LEVELS.map((level) => {
              const l = limits?.find((x) => x.risk_level === level);
              return (
                <label key={level} className="flex cursor-pointer items-start gap-3 rounded-md border border-zinc-800 p-3 has-[:checked]:border-zinc-400">
                  <input type="radio" name="risk_level" value={level} checked={draft.risk_level === level} onChange={() => set("risk_level", level)} className="mt-1" />
                  <span className="flex flex-col">
                    <span className="font-medium capitalize">{level}</span>
                    {l ? (
                      <span className="text-xs text-zinc-400">
                        Risk {formatPct(l.risk_per_trade)} per trade · max position {formatPct(l.max_position, 0)} · daily loss stop {formatPct(l.daily_loss)} · up to {l.max_open_positions} positions · kill switch at {formatPct(l.kill_drawdown)} drawdown
                      </span>
                    ) : null}
                  </span>
                </label>
              );
            })}
          </fieldset>
        </div>
      ) : null}

      {step === 3 ? (
        <div className="flex flex-col gap-4">
          <dl className="grid grid-cols-2 gap-2 text-sm">
            <dt className="text-zinc-500">Starting capital</dt>
            <dd>{formatMoney(draft.starting_capital)} + {formatMoney(draft.monthly_contribution || "0")}/month</dd>
            <dt className="text-zinc-500">Target</dt>
            <dd>{draft.target_pct}%/yr over {draft.horizon_years} years</dd>
            <dt className="text-zinc-500">Risk</dt>
            <dd className="capitalize">{draft.risk_level}, max drawdown {draft.drawdown_pct}%</dd>
          </dl>
          <section aria-label="Feasibility" className="rounded-lg border border-zinc-800 p-4 text-sm">
            {estimate ? (
              <div className="flex flex-col gap-2">
                <p className={estimate.realistic ? "font-medium text-emerald-400" : "font-medium text-amber-300"}>
                  {estimate.realistic ? "Looks realistic" : "Looks unrealistic"}: {formatPct(estimate.probability_of_target, 0)} chance of hitting the target
                </p>
                <p className="text-zinc-300">
                  Median outcome {formatPct(estimate.median_annual_return)}/yr · median max drawdown {formatPct(estimate.median_max_drawdown)} · 95th percentile {formatPct(estimate.p95_max_drawdown)}
                </p>
                {estimate.suggestions.map((s) => (
                  <p key={s} className="text-zinc-300">
                    {s}
                  </p>
                ))}
                <p className="text-xs text-zinc-500">Based on {estimate.source.label}.</p>
              </div>
            ) : estimateError ? (
              <p className="text-zinc-400">No estimate: {estimateError}</p>
            ) : (
              <p className="text-zinc-400">Estimating…</p>
            )}
          </section>
          {unrealistic ? (
            <label className="flex items-center gap-2 text-sm">
              <Checkbox checked={acknowledged} onCheckedChange={(v) => setAcknowledged(v === true)} aria-label="I understand the estimate" />
              I understand the estimate and want to save this goal anyway.
            </label>
          ) : null}
        </div>
      ) : null}

      {error ? (
        <p role="alert" className="text-sm text-red-400">
          {error}
        </p>
      ) : null}
      {result ? (
        <p role="status" className={result.ok ? "text-sm text-emerald-400" : "text-sm text-red-400"}>
          {result.text}
        </p>
      ) : null}

      <div className="flex gap-2">
        {step > 0 ? (
          <Button variant="ghost" onClick={() => setStep((s) => s - 1)}>
            Back
          </Button>
        ) : null}
        {step < STEPS.length - 1 ? (
          <Button onClick={next}>Next</Button>
        ) : (
          <Button onClick={save} disabled={unrealistic && !acknowledged}>
            Save goals
          </Button>
        )}
      </div>
    </div>
  );
}
