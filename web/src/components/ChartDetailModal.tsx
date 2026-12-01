import React, { useEffect, useState } from "react";
import {
  Button,
  ButtonGroup,
  Modal,
  ModalBody,
  ModalContent,
  ModalFooter,
  ModalHeader,
  Spinner,
} from "@heroui/react";
import { sentinelApi } from "../lib/api";
import type {
  ChartPeriod,
  DailySubPane,
  IntradaySeries,
  KlineSeries,
  RealtimeQuote,
} from "../types/api";
import { ashareTextClass, fmtSigned } from "../lib/format";
import { PERIOD_OPTIONS } from "./EtfGridWall";
import { IntradayMiniChart } from "./IntradayMiniChart";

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

export const ChartDetailModal: React.FC<ChartDetailModalProps> = ({
  isOpen,
  quote,
  initialPeriod,
  initialSubPane,
  intradayData,
  cachedKline,
  isDark,
  onClose,
}) => {
  const [modalPeriod, setModalPeriod] = useState<ChartPeriod>(initialPeriod);
  const [subPane, setSubPane] = useState<DailySubPane>(initialSubPane);
  const [localKline, setLocalKline] = useState<KlineSeries | undefined>(cachedKline);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    if (isOpen) {
      setModalPeriod(initialPeriod);
      setSubPane(initialSubPane);
    }
  }, [isOpen, initialPeriod, initialSubPane]);

  useEffect(() => {
    if (!isOpen || !quote || modalPeriod === "intraday") return;
    if (cachedKline && cachedKline.period === modalPeriod && cachedKline.bars.length > 0) {
      setLocalKline(cachedKline);
      return;
    }
    let cancelled = false;
    setLoading(true);
    sentinelApi
      .getSingleKline(quote.code, modalPeriod, 200)
      .then((res) => {
        if (!cancelled) setLocalKline(res);
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [isOpen, quote, modalPeriod, cachedKline]);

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
    <Modal isOpen={isOpen} onOpenChange={(open) => !open && onClose()} size="5xl" backdrop="opaque">
      <ModalContent className="rounded-2xl border border-divider bg-content1 shadow-none">
        <ModalHeader className="flex flex-wrap items-center justify-between gap-3 border-b border-divider px-6 py-4 pr-12">
          <div className="flex items-center gap-3">
            <span className="font-mono text-base font-medium text-foreground">{quote.code}</span>
            <span className="text-base font-medium text-foreground">{quote.name}</span>
            <span className="font-mono text-xs text-default-400">
              {quote.index_group} · {quote.exchange}
            </span>
            {loading && <Spinner size="sm" color="default" />}
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <ButtonGroup size="sm" variant="bordered">
              {PERIOD_OPTIONS.map((opt) => (
                <Button
                  key={opt.key}
                  color={modalPeriod === opt.key ? "primary" : "default"}
                  variant={modalPeriod === opt.key ? "solid" : "bordered"}
                  className="h-8 min-w-12 border-divider px-3 text-xs font-medium shadow-none"
                  onPress={() => setModalPeriod(opt.key)}
                >
                  {opt.label}
                </Button>
              ))}
            </ButtonGroup>

            {modalPeriod === "1d" && (
              <ButtonGroup size="sm" variant="bordered">
                <Button
                  color={subPane === "volume" ? "primary" : "default"}
                  variant={subPane === "volume" ? "solid" : "bordered"}
                  className="h-8 border-divider px-3 text-xs font-medium shadow-none"
                  onPress={() => setSubPane("volume")}
                >
                  成交额
                </Button>
                <Button
                  color={subPane === "net_flow" ? "primary" : "default"}
                  variant={subPane === "net_flow" ? "solid" : "bordered"}
                  className="h-8 border-divider px-3 text-xs font-medium shadow-none"
                  onPress={() => setSubPane("net_flow")}
                >
                  官方净申赎(亿)
                </Button>
              </ButtonGroup>
            )}
          </div>
        </ModalHeader>

        <ModalBody className="space-y-4 p-6">
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
            {stats.map((s) => (
              <div
                key={s.label}
                className="rounded-lg border border-divider bg-content2/50 px-3 py-2 tabular-nums"
              >
                <div className="text-xs text-default-400">{s.label}</div>
                <div className={`mt-1 font-mono text-sm font-medium ${s.cls}`}>{s.val}</div>
              </div>
            ))}
          </div>

          <div className="rounded-xl border border-divider bg-content1 p-2">
            <IntradayMiniChart
              quote={quote}
              period={modalPeriod}
              intradayData={intradayData}
              klineData={localKline}
              dailySubPane={subPane}
              isLarge
              isDark={isDark}
            />
          </div>
        </ModalBody>

        <ModalFooter className="flex items-center justify-between border-t border-divider px-6 py-3">
          <span className="text-xs text-default-400">
            K 线模式下支持滚轮或底部滑块缩放历史区间（前复权）
          </span>
          <Button
            size="sm"
            variant="bordered"
            className="h-8 rounded-lg border-divider px-4 text-xs"
            onPress={onClose}
          >
            关闭
          </Button>
        </ModalFooter>
      </ModalContent>
    </Modal>
  );
};
