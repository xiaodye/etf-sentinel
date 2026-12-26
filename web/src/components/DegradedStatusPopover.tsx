import { useEffect, useRef, useState } from "react";
import { Button, Popover } from "@heroui/react";
import { AlertTriangle } from "lucide-react";
import type { DegradedItem } from "../types/api";

interface DegradedStatusPopoverProps {
  items: DegradedItem[];
}

export function DegradedStatusPopover({ items }: DegradedStatusPopoverProps) {
  const [open, setOpen] = useState(false);
  const pinnedRef = useRef(false);
  const triggerPointerDownRef = useRef(false);
  const closeTimerRef = useRef<number | null>(null);

  const cancelClose = () => {
    if (closeTimerRef.current !== null) {
      window.clearTimeout(closeTimerRef.current);
      closeTimerRef.current = null;
    }
  };

  useEffect(() => {
    return () => {
      cancelClose();
    };
  }, []);

  useEffect(() => {
    if (items.length === 0) {
      cancelClose();
      pinnedRef.current = false;
      setOpen(false);
    }
  }, [items.length]);

  if (items.length === 0) return null;

  const handleMouseEnter = () => {
    cancelClose();
    setOpen(true);
  };

  const handleMouseLeave = () => {
    triggerPointerDownRef.current = false;
    if (pinnedRef.current) return;
    cancelClose();
    closeTimerRef.current = window.setTimeout(() => {
      setOpen(false);
    }, 180);
  };

  const handleOpenChange = (nextOpen: boolean) => {
    cancelClose();
    const clickedTriggerWhileHovered =
      !nextOpen && triggerPointerDownRef.current && !pinnedRef.current;
    triggerPointerDownRef.current = false;
    if (clickedTriggerWhileHovered) {
      pinnedRef.current = true;
      setOpen(true);
      return;
    }
    pinnedRef.current = nextOpen;
    setOpen(nextOpen);
  };

  return (
    <Popover isOpen={open} onOpenChange={handleOpenChange}>
      <Button
        size="sm"
        variant="outline"
        aria-label={`系统降级提示：当前 ${items.length} 项`}
        onPointerDown={() => {
          triggerPointerDownRef.current = true;
        }}
        onMouseEnter={handleMouseEnter}
        onMouseLeave={handleMouseLeave}
        className="h-8 gap-1.5 rounded-lg border-[#d97706]/40 bg-[#d97706]/10 px-2.5 text-xs font-medium text-[#b45309] hover:bg-[#d97706]/15 dark:border-[#e5a93c]/40 dark:bg-[#e5a93c]/12 dark:text-[#e5a93c] dark:hover:bg-[#e5a93c]/20"
      >
        <AlertTriangle className="h-3.5 w-3.5 shrink-0 stroke-[1.75]" />
        <span>
          {items.length === 1 ? items[0].label : `降级 ${items.length} 项`}
        </span>
        {items.length > 1 && (
          <span className="hidden 2xl:inline font-normal opacity-85">
            · {items[0].label}
          </span>
        )}
      </Button>
      <Popover.Content
        isNonModal
        placement="bottom end"
        onMouseEnter={handleMouseEnter}
        onMouseLeave={handleMouseLeave}
        className="w-80 sm:w-96 rounded-xl border border-border bg-surface p-0 shadow-lg"
      >
        <Popover.Dialog className="p-0 outline-none">
          <div className="flex items-center justify-between border-b border-border px-4 py-3">
            <div className="flex items-center gap-2">
              <AlertTriangle className="h-4 w-4 shrink-0 text-[#d97706] dark:text-[#e5a93c]" />
              <Popover.Heading className="text-sm font-semibold text-foreground">
                系统降级诊断 ({items.length})
              </Popover.Heading>
            </div>
            <span className="font-mono text-[11px] text-muted">分级健康诊断</span>
          </div>
          <div className="max-h-80 divide-y divide-border overflow-y-auto">
            {items.map((item) => {
              const isWarn = item.severity === "warning";
              return (
                <div key={item.code} className="space-y-1 px-4 py-3">
                  <div className="flex items-center justify-between gap-2">
                    <div className="flex items-center gap-1.5">
                      <span
                        className={`h-2 w-2 shrink-0 rounded-full ${
                          isWarn
                            ? "bg-[#d97706] dark:bg-[#e5a93c]"
                            : "bg-sky-500 dark:bg-sky-400"
                        }`}
                      />
                      <span className="text-xs font-semibold text-foreground">
                        {item.label}
                      </span>
                    </div>
                    <span className="rounded bg-surface-secondary px-1.5 py-0.5 font-mono text-[10px] text-muted">
                      {item.code}
                    </span>
                  </div>
                  <p className="pl-3.5 text-xs leading-relaxed text-muted">
                    {item.detail}
                  </p>
                </div>
              );
            })}
          </div>
          <div className="border-t border-border bg-surface-secondary/40 px-4 py-2 text-[11px] text-muted">
            仅核心失明异常推飞书（全源断连、主源退化满 5m、基线不足 3 日）；东财主力流与份额异常仅看板与日报展示。
          </div>
        </Popover.Dialog>
      </Popover.Content>
    </Popover>
  );
}
