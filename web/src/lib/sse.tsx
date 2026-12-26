import { createContext, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "@heroui/react";
import { sentinelApi } from "./api";
import { getSignalVisualStyle } from "./format";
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
const INITIAL_RECONNECT_MS = 3_000;
const MAX_RECONNECT_MS = 30_000;

export function SseProvider({ children }: { children: ReactNode }) {
  const queryClient = useQueryClient();
  const [status, setStatus] = useState<SseConnectionState>("connecting");
  const disconnectTimerRef = useRef<number | null>(null);
  const reconnectTimerRef = useRef<number | null>(null);
  const lastIntradaySyncRef = useRef<number>(0);

  useEffect(() => {
    if (typeof window === "undefined" || typeof EventSource === "undefined") {
      setStatus("fallback");
      return;
    }

    let disposed = false;
    let activeEs: EventSource | null = null;
    let reconnectDelayMs = INITIAL_RECONNECT_MS;

    const clearDisconnectTimer = () => {
      if (disconnectTimerRef.current !== null) {
        window.clearTimeout(disconnectTimerRef.current);
        disconnectTimerRef.current = null;
      }
    };

    const clearReconnectTimer = () => {
      if (reconnectTimerRef.current !== null) {
        window.clearTimeout(reconnectTimerRef.current);
        reconnectTimerRef.current = null;
      }
    };

    const markConnected = () => {
      if (disposed) return;
      clearDisconnectTimer();
      clearReconnectTimer();
      reconnectDelayMs = INITIAL_RECONNECT_MS;
      setStatus("connected");
    };

    const scheduleReconnect = () => {
      if (disposed || reconnectTimerRef.current !== null) return;
      const delay = reconnectDelayMs;
      reconnectDelayMs = Math.min(MAX_RECONNECT_MS, reconnectDelayMs * 2);
      reconnectTimerRef.current = window.setTimeout(() => {
        reconnectTimerRef.current = null;
        if (!disposed) {
          connect();
        }
      }, delay);
    };

    const connect = () => {
      if (disposed) return;
      if (activeEs) {
        activeEs.close();
        activeEs = null;
      }

      const es = new EventSource("/api/stream");
      activeEs = es;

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

          const live = queryClient.getQueryData<LiveResponse>(["live"]);
          const health = queryClient.getQueryData<HealthResponse>(["health"]);
          const isMuted =
            alert.push_error === "muted" ||
            (alert.level !== "HEALTH" && Boolean(live?.muted ?? health?.muted));
          if (isMuted) return;

          const description = alert.summary ? alert.summary.slice(0, 140) : undefined;
          const style = getSignalVisualStyle(alert.level, alert.direction);
          const timeout = alert.level === "STRONG" ? 8000 : 6000;
          toast[style.toastKind](alert.title, { description, timeout });
        } catch {
          // ignore malformed alert frame
        }
      });

      es.addEventListener("alert_updated", () => {
        markConnected();
        void queryClient.invalidateQueries({ queryKey: ["alerts"] });
      });

      es.onerror = () => {
        if (disposed) return;
        if (disconnectTimerRef.current === null) {
          disconnectTimerRef.current = window.setTimeout(() => {
            if (!disposed) {
              setStatus("fallback");
            }
          }, FALLBACK_THRESHOLD_MS);
        }
        // If browser gave up (e.g. HTTP 502/503 during restart -> CLOSED), reconnect with backoff
        if (es.readyState === EventSource.CLOSED) {
          es.close();
          if (activeEs === es) activeEs = null;
          scheduleReconnect();
        }
      };
    };

    connect();

    return () => {
      disposed = true;
      clearDisconnectTimer();
      clearReconnectTimer();
      if (activeEs) {
        activeEs.close();
        activeEs = null;
      }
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

export function useLiveQuery() {
  const { isFallbackPolling } = useSseStatus();
  return useQuery({
    queryKey: ["live"],
    queryFn: () => sentinelApi.getLive(false),
    refetchInterval: isFallbackPolling ? 8_000 : false,
  });
}
