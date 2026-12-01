export function fmtSigned(v: number | null | undefined, digits = 2, suffix = ""): string {
  const n = Number(v || 0);
  const s = n > 0 ? `+${n.toFixed(digits)}` : n.toFixed(digits);
  return `${s}${suffix}`;
}

/** A股红涨绿跌语义色（适配哑光石墨色阶） */
export function ashareTextClass(v: number | null | undefined): string {
  const n = Number(v || 0);
  if (n > 0) return "text-[#dc2626] dark:text-[#e5484d]";
  if (n < 0) return "text-[#16a34a] dark:text-[#4cc38a]";
  return "text-default-500";
}

export function ashareBgClass(v: number | null | undefined): string {
  const n = Number(v || 0);
  if (n > 0) return "bg-[#dc2626]/10 text-[#dc2626] dark:bg-[#e5484d]/10 dark:text-[#e5484d] border-[#dc2626]/25 dark:border-[#e5484d]/25";
  if (n < 0) return "bg-[#16a34a]/10 text-[#16a34a] dark:bg-[#4cc38a]/10 dark:text-[#4cc38a] border-[#16a34a]/25 dark:border-[#4cc38a]/25";
  return "bg-content2 text-default-500 border-divider";
}

export function formatDirectionCn(dir: string): string {
  if (dir === "BUY") return "护盘";
  if (dir === "SELL") return "派发";
  return "分歧";
}

export function formatAlertBadge(level: string, dir: string): string {
  if (level === "HEALTH") return "系统健康";
  if (level === "STRONG") {
    return dir === "SELL" ? "强共振 · 派发" : dir === "BUY" ? "强共振 · 护盘" : "强共振 · 分歧";
  }
  if (level === "WARN") {
    return dir === "SELL" ? "单只异动 · 偏卖" : dir === "BUY" ? "单只异动 · 偏买" : "单只异动";
  }
  return "平稳";
}
