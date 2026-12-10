import { Button, Modal } from "@heroui/react";
import type { IntradaySeries, RealtimeQuote } from "../types/api";
import { ashareTextClass, fmtSigned } from "../lib/format";
import { IntradayMiniChart } from "./IntradayMiniChart";

interface ChartDetailModalProps {
  isOpen: boolean;
  quote: RealtimeQuote | null;
  intradayData?: IntradaySeries;
  isDark: boolean;
  onClose: () => void;
}

export function ChartDetailModal({
  isOpen,
  quote,
  intradayData,
  isDark,
  onClose,
}: ChartDetailModalProps) {
  if (!quote) return null;

  const amtYi = (quote.amount || 0) / 1e8;
  const mainYi = (quote.main_net_inflow || 0) / 1e8;

  const stats = [
    {
      label: "现价 / 涨跌幅",
      val: `${quote.price.toFixed(3)} (${fmtSigned(quote.pct_chg, 2, "%")})`,
      cls: ashareTextClass(quote.pct_chg),
    },
    {
      label: "相对基准指数溢价",
      val: fmtSigned(quote.rel_premium_pct, 2, "%"),
      cls: ashareTextClass(quote.rel_premium_pct),
    },
    {
      label: "5m 量比 / 成交",
      val: `${quote.vol_ratio_5m.toFixed(2)}x / ${quote.amount_5m_wan.toFixed(0)}万`,
      cls: quote.vol_ratio_5m >= 3 ? "text-[#dc2626] dark:text-[#e5484d]" : "",
    },
    {
      label: "全天累计成交",
      val: `${amtYi.toFixed(2)} 亿元`,
      cls: "",
    },
    {
      label: "主力净流入",
      val: `${fmtSigned(mainYi, 2)} 亿元`,
      cls: ashareTextClass(mainYi),
    },
    {
      label: "五档委买 / 委卖",
      val: `${quote.bid5_amount_wan.toFixed(0)}万 / ${quote.ask5_amount_wan.toFixed(0)}万`,
      cls: "",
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
            </div>
          </Modal.Header>

          <Modal.Body className="space-y-4 p-6">
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
              {stats.map((s) => (
                <div
                  key={s.label}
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
                period="intraday"
                intradayData={intradayData}
                isLarge
                isDark={isDark}
              />
            </div>
          </Modal.Body>

          <Modal.Footer className="flex items-center justify-between border-t border-border px-6 py-3">
            <span className="text-xs text-muted">
              支持鼠标滚轮与底部滑块自由缩放分时区间 · 上窗格价格/VWAP · 下窗格红绿成交额/≥3x金色爆量/10日基线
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
