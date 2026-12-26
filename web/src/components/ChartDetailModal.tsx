import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Button, Modal, Spinner } from "@heroui/react";
import { sentinelApi } from "../lib/api";
import type {
  ChartPeriod,
  DailySubPane,
  IntradaySeries,
  KlineSeries,
  RealtimeQuote,
} from "../types/api";
import {
  ashareTextClass,
  describeVolRatio5m,
  fmtSigned,
  formatActionPattern,
  getEffectivePremium,
} from "../lib/format";
import { IntradayMiniChart } from "./IntradayMiniChart";
import { PeriodControls } from "./PeriodControls";

interface ChartDetailModalProps {
  isOpen: boolean;
  quote: RealtimeQuote | null;
  initialPeriod: ChartPeriod;
  initialSubPane: DailySubPane;
  intradayData?: IntradaySeries;
  cachedKline?: KlineSeries;
  isDark: boolean;
  onClose: () => void;
}

export function ChartDetailModal({
  isOpen,
  quote,
  initialPeriod,
  initialSubPane,
  intradayData,
  cachedKline,
  isDark,
  onClose,
}: ChartDetailModalProps) {
  const [modalPeriod, setModalPeriod] = useState<ChartPeriod>(initialPeriod);
  const [subPane, setSubPane] = useState<DailySubPane>(initialSubPane);

  useEffect(() => {
    if (isOpen) {
      setModalPeriod(initialPeriod);
      setSubPane(initialSubPane);
    }
  }, [isOpen, initialPeriod, initialSubPane]);

  const isKline = modalPeriod !== "intraday";
  const initialMatchedKline =
    isKline && cachedKline && cachedKline.period === modalPeriod ? cachedKline : undefined;

  const { data: singleKline, isFetching: klineFetching } = useQuery({
    queryKey: ["kline-single", quote?.code, modalPeriod],
    queryFn: () =>
      sentinelApi.getSingleKline(
        quote!.code,
        modalPeriod as Exclude<ChartPeriod, "intraday">,
        180
      ),
    enabled: isOpen && Boolean(quote) && isKline,
    placeholderData: initialMatchedKline,
    staleTime: modalPeriod === "5m" || modalPeriod === "15m" ? 15_000 : 60_000,
  });

  if (!quote) return null;

  const amtYi = (quote.amount || 0) / 1e8;
  const vr = describeVolRatio5m(quote);
  const prem = getEffectivePremium(quote);
  const deltaPrem = Number(quote.delta_prem_60s || 0);
  const effOfi = quote.ofi_60s ?? quote.ofi_300s ?? null;
  const patLabel = formatActionPattern(quote.action_pattern);
  const score = Number(quote.confidence_score || 0);

  const stats = [
    {
      label: "现价 / 涨跌幅",
      val: `${quote.price.toFixed(3)} (${fmtSigned(quote.pct_chg, 2, "%")})`,
      cls: ashareTextClass(quote.pct_chg),
      title: quote.vwap && quote.vwap > 0 ? `当日均价 VWAP ${quote.vwap.toFixed(4)}` : "",
    },
    {
      label: prem.isIopv ? "真 IOPV / 折溢价" : "代理折溢价（相对指数）",
      val:
        prem.isIopv && quote.iopv
          ? `${quote.iopv.toFixed(4)} (${fmtSigned(prem.value, 2, "%")})`
          : `${fmtSigned(prem.value, 2, "%")}${deltaPrem !== 0 ? ` (Δ60s ${fmtSigned(deltaPrem, 2, "%")})` : ""}`,
      cls: ashareTextClass(prem.value),
      title:
        prem.isIopv && quote.iopv
          ? `交易所实时参考净值 IOPV ${quote.iopv.toFixed(4)} · 60s跃迁 ${fmtSigned(deltaPrem, 2, "%")}`
          : "当前无实时 IOPV，自动回退至相对基准指数涨跌幅差",
    },
    {
      label: "5m 量比 / 成交",
      val: `${vr.text} / ${quote.amount_5m_wan.toFixed(0)}万`,
      cls: vr.colorCls,
      title: vr.title,
    },
    {
      label: "主动订单流 OFI / 置信度",
      val: `${effOfi !== null ? fmtSigned(effOfi, 2) : "--"}${score > 0 ? ` · ${score}分` : ""}`,
      cls: effOfi !== null ? ashareTextClass(effOfi) : "",
      title: patLabel ? `行为形态：${patLabel} · 60s/5m 归一化主动买卖净占比` : "60s/5m 归一化主动买卖净占比",
    },
    {
      label: "盘中估算净流(估)",
      val: `${fmtSigned(quote.est_intraday_net_flow_yi ?? 0, 2, "亿")} / ${amtYi.toFixed(1)}亿`,
      cls: ashareTextClass(quote.est_intraday_net_flow_yi),
      title: "盘中主动流 + 真IOPV 修正估算口径 / 全天累计成交额",
    },
    {
      label: "五档委买 / 委卖",
      val: `${quote.bid5_amount_wan.toFixed(0)}万 / ${quote.ask5_amount_wan.toFixed(0)}万`,
      cls: "",
      title: `全天累计成交 ${amtYi.toFixed(2)} 亿元`,
    },
  ];

  return (
    <Modal.Backdrop
      isOpen={isOpen}
      onOpenChange={(open) => {
        if (!open) onClose();
      }}
      isDismissable
      variant="opaque"
    >
      <Modal.Container size="cover" placement="center" scroll="inside">
        <Modal.Dialog className="w-full max-w-5xl rounded-2xl border border-border bg-surface p-0 shadow-xl">
          <Modal.CloseTrigger />
          <Modal.Header className="flex flex-wrap items-center justify-between gap-3 border-b border-border px-6 py-4 pr-12">
            <div className="flex items-center gap-3">
              <Modal.Heading className="font-mono text-base font-semibold text-foreground">
                {quote.code}
              </Modal.Heading>
              <span className="text-base font-medium text-foreground">{quote.name}</span>
              <span className="font-mono text-xs text-muted">
                {quote.index_group} · {quote.exchange}
              </span>
              {patLabel && (
                <span className="rounded bg-surface-secondary px-2 py-0.5 text-xs font-medium text-foreground">
                  {patLabel}
                  {score > 0 ? ` · ${score}/100` : ""}
                </span>
              )}
              {klineFetching && <Spinner size="sm" />}
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <PeriodControls
                period={modalPeriod}
                onChangePeriod={setModalPeriod}
                dailySubPane={subPane}
                onChangeDailySubPane={setSubPane}
                compact
              />
            </div>
          </Modal.Header>

          <Modal.Body className="space-y-4 p-6">
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
              {stats.map((s) => (
                <div
                  key={s.label}
                  title={s.title || undefined}
                  className="rounded-lg border border-border bg-surface-secondary/60 px-3 py-2 tabular-nums"
                >
                  <div className="text-xs text-muted">{s.label}</div>
                  <div className={`mt-1 font-mono text-sm font-medium ${s.cls}`}>
                    {s.val}
                  </div>
                </div>
              ))}
            </div>

            <div className="rounded-xl border border-border bg-surface p-2">
              <IntradayMiniChart
                quote={quote}
                period={modalPeriod}
                intradayData={intradayData}
                klineData={singleKline ?? initialMatchedKline}
                dailySubPane={subPane}
                isLarge
                isDark={isDark}
              />
            </div>
          </Modal.Body>

          <Modal.Footer className="flex items-center justify-between border-t border-border px-6 py-3">
            <span className="text-xs text-muted">
              {modalPeriod === "intraday"
                ? "分时模式下支持滚轮与底部滑块缩放区间 · 上窗格价格/VWAP · 下窗格成交额/≥3x金色爆量/15日中位基线"
                : "前复权 K 线支持鼠标滚轮与底部滑块缩放历史区间 · MA5/10/20/60 均线"}
            </span>
            <Button
              size="sm"
              variant="outline"
              className="h-8 rounded-lg px-4 text-xs"
              onPress={onClose}
            >
              关闭
            </Button>
          </Modal.Footer>
        </Modal.Dialog>
      </Modal.Container>
    </Modal.Backdrop>
  );
}
