export const CHART_MONO_FONT =
  '"JetBrains Mono", "SF Mono", "IBM Plex Mono", ui-monospace, Menlo, monospace';

export interface ChartPalette {
  upColor: string;
  downColor: string;
  vwapColor: string;
  accentBlue: string;
  maColors: {
    ma5: string;
    ma10: string;
    ma20: string;
    ma60: string;
  };
  axisLabelColor: string;
  splitLineColor: string;
  tooltipBg: string;
  tooltipBorder: string;
  tooltipText: string;
}

export function getChartPalette(isDark: boolean): ChartPalette {
  const vwapColor = isDark ? "#e5a93c" : "#d97706";
  return {
    upColor: isDark ? "#e5484d" : "#dc2626",
    downColor: isDark ? "#4cc38a" : "#16a34a",
    vwapColor,
    accentBlue: isDark ? "#60a5fa" : "#2563eb",
    maColors: {
      ma5: vwapColor,
      ma10: isDark ? "#a1a1a6" : "#525252",
      ma20: isDark ? "#85858b" : "#737373",
      ma60: isDark ? "#60a5fa" : "#2563eb",
    },
    axisLabelColor: isDark ? "#85858b" : "#737373",
    splitLineColor: isDark ? "rgba(237, 237, 237, 0.08)" : "rgba(23, 23, 23, 0.08)",
    tooltipBg: isDark ? "#19191b" : "#ffffff",
    tooltipBorder: isDark ? "rgba(237, 237, 237, 0.14)" : "rgba(23, 23, 23, 0.12)",
    tooltipText: isDark ? "#ededed" : "#171717",
  };
}
