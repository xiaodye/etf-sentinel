export function fmtSigned(v: number | null | undefined, digits = 2, suffix = ""): string {
  const n = Number(v || 0);
  const s = n > 0 ? `+${n.toFixed(digits)}` : n.toFixed(digits);
  return `${s}${suffix}`;
}

/** A股红涨绿跌语义色 */
export function ashareTextClass(v: number | null | undefined): string {
  const n = Number(v || 0);
  if (n > 0) return "text-rose-500 dark:text-rose-400";
  if (n < 0) return "text-emerald-600 dark:text-emerald-400";
  return "text-default-500";
}

export function ashareBgClass(v: number | null | undefined): string {
  const n = Number(v || 0);
  if (n > 0) return "bg-rose-500/10 text-rose-500 border-rose-500/30";
  if (n < 0) return "bg-emerald-500/10 text-emerald-500 border-emerald-500/30";
  return "bg-default-100 text-default-600 border-default-200";
}
