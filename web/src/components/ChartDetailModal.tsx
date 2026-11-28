import React from "react";
import {
  Button,
  Chip,
  Modal,
  ModalBody,
  ModalContent,
  ModalFooter,
  ModalHeader,
} from "@heroui/react";
import type { IntradaySeries, RealtimeQuote } from "../types/api";
import { ashareTextClass, fmtSigned } from "../lib/format";
import { IntradayMiniChart } from "./IntradayMiniChart";

interface ChartDetailModalProps {
  isOpen: boolean;
  quote: RealtimeQuote | null;
  seriesData?: IntradaySeries;
  isDark: boolean;
  onClose: () => void;
}

export const ChartDetailModal: React.FC<ChartDetailModalProps> = ({
  isOpen,
  quote,
  seriesData,
  isDark,
  onClose,
}) => {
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
        <ModalHeader className="flex flex-wrap items-center justify-between gap-2 border-b border-divider">
          <div className="flex items-center gap-2.5">
            <span className="font-mono text-lg font-bold">{quote.code}</span>
            <span className="text-base font-semibold">{quote.name}</span>
            <Chip size="sm" variant="flat" color="primary">
              {quote.index_group}
            </Chip>
            <span className="text-xs font-normal text-default-400">
              分时日期：{seriesData?.trade_date || "--"}（共 {seriesData?.bars?.length || 0} 分钟）
            </span>
          </div>
        </ModalHeader>

        <ModalBody className="py-4 space-y-4">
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
            <IntradayMiniChart quote={quote} seriesData={seriesData} isLarge isDark={isDark} />
          </div>
        </ModalBody>

        <ModalFooter className="border-t border-divider py-2.5">
          <Button size="sm" variant="flat" onPress={onClose}>
            关闭
          </Button>
        </ModalFooter>
      </ModalContent>
    </Modal>
  );
};
