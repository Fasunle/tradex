/**
 * Display formatting for money and ratios.
 *
 * The API sends money as Decimal strings. The dashboard never turns them into floats: rounding
 * and the percent shift use BigInt (exact). Statistics (feasibility probabilities) arrive as
 * numbers and are formatted as such (ADR 0002).
 */

const DASH = "—";
const DECIMAL = /^(-)?(\d+)(?:\.(\d+))?$/;

interface Dec {
  neg: boolean;
  units: bigint; // absolute value scaled by 10^scale
  scale: number;
}

function parse(value: string): Dec | null {
  const m = DECIMAL.exec(value.trim());
  if (!m) return null;
  const frac = m[3] ?? "";
  return { neg: m[1] === "-", units: BigInt(`${m[2]}${frac}`), scale: frac.length };
}

/** Round to `dp` decimals, half away from zero. */
function round(d: Dec, dp: number): Dec {
  if (d.scale <= dp) return { neg: d.neg, units: d.units * 10n ** BigInt(dp - d.scale), scale: dp };
  const div = 10n ** BigInt(d.scale - dp);
  const q = d.units / div;
  const units = (d.units % div) * 2n >= div ? q + 1n : q;
  return { neg: d.neg, units, scale: dp };
}

/** ×100: move the decimal point two places right. */
function percent(d: Dec): Dec {
  return d.scale >= 2
    ? { ...d, scale: d.scale - 2 }
    : { ...d, units: d.units * 10n ** BigInt(2 - d.scale), scale: 0 };
}

function digits(d: Dec, group: boolean): string {
  const s = d.units.toString().padStart(d.scale + 1, "0");
  const int = s.slice(0, s.length - d.scale);
  const frac = s.slice(s.length - d.scale);
  const grouped = group ? int.replace(/\B(?=(\d{3})+(?!\d))/g, ",") : int;
  return d.scale ? `${grouped}.${frac}` : grouped;
}

function sign(d: Dec, signed: boolean): string {
  if (d.units === 0n) return "";
  if (d.neg) return "-";
  return signed ? "+" : "";
}

export interface SignOption {
  signed?: boolean;
}

export function formatMoney(value: string | null | undefined, { signed = false }: SignOption = {}): string {
  const d = value == null ? null : parse(value);
  if (!d) return DASH;
  const r = round(d, 2);
  return `${sign(r, signed)}$${digits(r, true)}`;
}

export function formatPct(
  ratio: string | number | null | undefined,
  dp = 1,
  { signed = false }: SignOption = {},
): string {
  if (ratio == null || (typeof ratio === "number" && !Number.isFinite(ratio))) return DASH;
  const d = parse(typeof ratio === "number" ? ratio.toFixed(10) : ratio);
  if (!d) return DASH;
  const r = round(percent(d), dp);
  return `${sign(r, signed)}${digits(r, false)}%`;
}

export function formatQty(value: string | null | undefined): string {
  const d = value == null ? null : parse(value);
  if (!d) return DASH;
  const s = digits(d, false);
  return s.includes(".") ? s.replace(/\.?0+$/, "") : s;
}

export function signOf(value: string): -1 | 0 | 1 {
  const d = parse(value);
  if (!d || d.units === 0n) return 0;
  return d.neg ? -1 : 1;
}


/** `part / whole` as a percentage, exactly (BigInt), e.g. exposure vs trading capital. */
export function formatShare(part: string, whole: string, dp = 1): string {
  const a = parse(part);
  const b = parse(whole);
  if (!a || !b || b.units === 0n) return DASH;
  const scale = 12;
  // (a / b) with both scales aligned, kept to `scale` decimals.
  const num = a.units * 10n ** BigInt(b.scale + scale);
  const den = b.units * 10n ** BigInt(a.scale);
  const ratio: Dec = { neg: a.neg !== b.neg, units: num / den, scale };
  const r = round(percent(ratio), dp);
  return `${sign(r, false)}${digits(r, false)}%`;
}

/** "0.1875" → "18.75" (for a percent input), exact. Empty for a missing value. */
export function ratioToPercent(ratio: string | null | undefined): string {
  const d = ratio == null ? null : parse(ratio);
  if (!d) return "";
  const s = digits(percent(d), false);
  return (d.neg && d.units !== 0n ? "-" : "") + (s.includes(".") ? s.replace(/\.?0+$/, "") : s);
}

/** "18.75" → "0.1875" (what the API stores), exact; null if it isn't a plain number. */
export function percentToRatio(pct: string): string | null {
  const d = parse(pct);
  if (!d) return null;
  const s = digits({ ...d, scale: d.scale + 2 }, false);
  const trimmed = s.includes(".") ? s.replace(/\.?0+$/, "") : s;
  return (d.neg && d.units !== 0n ? "-" : "") + trimmed;
}

/** Time in trade: "12m", "2h 5m", "3d 4h" (the two biggest units). */
export function formatDuration(ms: number): string {
  const minutes = Math.max(0, Math.floor(ms / 60_000));
  const days = Math.floor(minutes / 1440);
  const hours = Math.floor((minutes % 1440) / 60);
  if (days > 0) return `${days}d ${hours}h`;
  if (hours > 0) return `${hours}h ${minutes % 60}m`;
  return `${minutes}m`;
}

const USD_AMOUNT = /^\d{1,12}(\.\d{1,2})?$/;

/** A positive USD amount as typed in a form: digits with at most two decimals. */
export const isUsdAmount = (text: string): boolean => USD_AMOUNT.test(text) && Number(text) > 0;

/** The test trade's reserved bot id (spec 016) in words; every other bot by its name. */
export function botLabel(id: string): string {
  return id === "test:trade" ? "Test trade" : id;
}
