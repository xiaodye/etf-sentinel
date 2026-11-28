import React, { useEffect, useState } from "react";
import {
  Button,
  ButtonGroup,
  Chip,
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
      cls: quote.vol_ratio_5m >= 3 ? "text-rose-500" : "",
    },
    {
      label: "全天累计成交",
      val: `${amtYi.toFixed(2)} 亿元`,
      cls: "",
    },
    {
      label: "东财主力净流入",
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
    <Modal isOpen={isOpen} onOpenChange={(open) => !open && onClose()} size="5xl" backdrop="blur">
      <ModalContent>
        <ModalHeader className="flex flex-wrap items-center justify-between gap-3 border-b border-divider pr-10">
          <div className="flex items-center gap-2.5">
            <span className="font-mono text-lg font-bold">{quote.code}</span>
            <span className="text-base font-semibold">{quote.name}</span>
            <Chip size="sm" variant="flat" color="primary">
              {quote.index_group}
            </Chip>
            {loading && <Spinner size="sm" />}
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <ButtonGroup size="sm" variant="bordered">
              {PERIOD_OPTIONS.map((opt) => (
                <Button
                  key={opt.key}
                  color={modalPeriod === opt.key ? "primary" : "default"}
                  variant={modalPeriod === opt.key ? "solid" : "bordered"}
                  className="min-w-11 px-2.5 text-xs font-semibold"
                  onPress={() => setModalPeriod(opt.key)}
                >
                  {opt.label}
                </Button>
              ))}
            </ButtonGroup>

            {modalPeriod === "1d" && (
              <ButtonGroup size="sm" variant="flat">
                <Button
                  color={subPane === "volume" ? "secondary" : "default"}
                  variant={subPane === "volume" ? "flat" : "bordered"}
                  className="px-2.5 text-xs"
                  onPress={() => setSubPane("volume")}
                >
                  成交额
                </Button>
                <Button
                  color={subPane === "net_flow" ? "danger" : "default"}
                  variant={subPane === "net_flow" ? "flat" : "bordered"}
                  className="px-2.5 text-xs font-semibold"
                  onPress={() => setSubPane("net_flow")}
                >
                  官方净申赎(亿)
                </Button>
              </ButtonGroup>
            )}
          </div>
        </ModalHeader>

        <ModalBody className="py-4 space-y-3.5">
          <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-3 lg:grid-cols-6">
            {stats.map((s) => (
              <div
                key={s.label}
                className="rounded-xl border border-default-200/70 bg-default-50/50 px-3 py-2 tabular-nums"
              >
                <div className="text-[11px] text-default-400">{s.label}</div>
                <div className={`mt-0.5 text-sm font-bold ${s.cls}`}>{s.val}</div>
              </div>
            ))}
          </div>

          <div className="rounded-xl border border-default-200/70 bg-content1 p-2">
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

        <ModalFooter className="flex items-center justify-between border-t border-divider py-2.5">
          <span className="text-xs text-default-400">
            提示：K 线模式下支持鼠标滚轮或底部滑块自由缩放历史区间（前复权）。
          </span>
          <Button size="sm" variant="flat" onPress={onClose}>
            关闭
          </Button>
        </ModalFooter>
      </ModalContent>
    </Modal>
  );
};
