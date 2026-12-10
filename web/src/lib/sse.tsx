import { createContext, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { toast } from "@heroui/react";
import type { AlertItem, HealthResponse, LiveResponse } from "../types/api";

export type SseConnectionState = "connecting" | "connected" | "fallback";

interface SseContextValue {
  status: SseConnectionState;
  isFallbackPolling: boolean;
}

const SseContext = createContext<SseContextValue>({
  status: "connecting",
  isFallbackPolling: false,
});

const FALLBACK_THRESHOLD_MS = 10_000;
const INTRADAY_REFRESH_THROTTLE_MS = 12_000;

export function SseProvider({ children }: { children: ReactNode }) {
  const queryClient = useQueryClient();
  const [status, setStatus] = useState<SseConnectionState>("connecting");
  const disconnectTimerRef = useRef<number | null>(null);
  const lastIntradaySyncRef = useRef<number>(0);

  useEffect(() => {
    if (typeof window === "undefined" || typeof EventSource === "undefined") {
      setStatus("fallback");
      return;
    }

    let closed = false;
    const es = new EventSource("/api/stream");

    const clearDisconnectTimer = () => {
      if (disconnectTimerRef.current !== null) {
        window.clearTimeout(disconnectTimerRef.current);
        disconnectTimerRef.current = null;
      }
    };

    const markConnected = () => {
      if (closed) return;
      clearDisconnectTimer();
      setStatus("connected");
    };

    es.onopen = () => {
      markConnected();
    };

    es.addEventListener("snapshot", (ev: MessageEvent) => {
      markConnected();
      try {
        const snapshot = JSON.parse(ev.data) as LiveResponse;
        queryClient.setQueryData<LiveResponse>(["live"], snapshot);
        queryClient.setQueryData<HealthResponse | undefined>(["health"], (prev) => ({
          status: prev?.status || "ok",
          now: snapshot.now,
          market_status: snapshot.market_status,
          source: snapshot.source,
          last_poll_at: snapshot.last_poll_at,
          consecutive_errors: prev?.consecutive_errors ?? 0,
          feishu_configured: snapshot.feishu_configured,
          backfill_status: snapshot.backfill_status,
          muted: snapshot.muted,
          mute_state: snapshot.mute_state,
        }));

        const nowMs = Date.now();
        if (nowMs - lastIntradaySyncRef.current >= INTRADAY_REFRESH_THROTTLE_MS) {
          lastIntradaySyncRef.current = nowMs;
          void queryClient.invalidateQueries({ queryKey: ["intraday-batch"] });
        }
      } catch {
        // ignore malformed frame
      }
    });

    es.addEventListener("alert", (ev: MessageEvent) => {
      markConnected();
      try {
        const alert = JSON.parse(ev.data) as AlertItem;
        void queryClient.invalidateQueries({ queryKey: ["alerts"] });
        const description = alert.summary ? alert.summary.slice(0, 140) : undefined;
        if (alert.level === "STRONG") {
          if (alert.direction === "SELL") {
            toast.success(alert.title, { description, timeout: 8000 });
          } else {
            toast.danger(alert.title, { description, timeout: 8000 });
          }
        } else if (alert.level === "WARN") {
          toast.warning(alert.title, { description, timeout: 6000 });
        } else {
          toast.info(alert.title, { description, timeout: 6000 });
        }
      } catch {
        // ignore malformed alert frame
      }
    });

    es.onerror = () => {
      if (closed) return;
      if (disconnectTimerRef.current === null) {
        disconnectTimerRef.current = window.setTimeout(() => {
          if (!closed) {
            setStatus("fallback");
          }
        }, FALLBACK_THRESHOLD_MS);
      }
    };

    return () => {
      closed = true;
      clearDisconnectTimer();
      es.close();
    };
  }, [queryClient]);

  return (
    <SseContext.Provider
      value={{
        status,
        isFallbackPolling: status === "fallback",
      }}
    >
      {children}
    </SseContext.Provider>
  );
}

export function useSseStatus(): SseContextValue {
  return useContext(SseContext);
}
