import { useState, type ReactNode } from "react";
import {
  QueryClient,
  QueryClientProvider,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import {
  HeadContent,
  Outlet,
  Scripts,
  createRootRouteWithContext,
} from "@tanstack/react-router";
import { Toast, toast } from "@heroui/react";
import { TopNavbar } from "../components/TopNavbar";
import { sentinelApi } from "../lib/api";
import { SseProvider, useSseStatus } from "../lib/sse";
import { THEME_INIT_SCRIPT, ThemeProvider } from "../lib/theme";
import appCss from "../index.css?url";

export interface RouterContext {
  queryClient: QueryClient;
}

export const Route = createRootRouteWithContext<RouterContext>()({
  head: () => ({
    meta: [
      { charSet: "utf-8" },
      { name: "viewport", content: "width=device-width, initial-scale=1" },
      { title: "ETF Sentinel · 国家队宽基资金监控" },
    ],
    links: [
      { rel: "icon", type: "image/svg+xml", href: "/favicon.svg" },
      { rel: "stylesheet", href: appCss },
    ],
    scripts: [
      {
        children: THEME_INIT_SCRIPT,
      },
    ],
  }),
  component: RootComponent,
});

function AppShell() {
  const queryClient = useQueryClient();
  const { status: sseStatus, isFallbackPolling } = useSseStatus();
  const [refreshing, setRefreshing] = useState(false);

  const { data: live } = useQuery({
    queryKey: ["live"],
    queryFn: () => sentinelApi.getLive(false),
    refetchInterval: isFallbackPolling ? 8_000 : false,
  });

  const { data: health } = useQuery({
    queryKey: ["health"],
    queryFn: sentinelApi.getHealth,
    refetchInterval: isFallbackPolling ? 15_000 : 30_000,
  });

  const muteMutation = useMutation({
    mutationFn: (minutes: number) => sentinelApi.setMute(minutes),
    onSuccess: (res) => {
      if (res.muted) {
        toast.warning("已开启盘中静音 30 分钟");
      } else {
        toast.success("已恢复盘中飞书推送");
      }
      void queryClient.invalidateQueries({ queryKey: ["live"] });
      void queryClient.invalidateQueries({ queryKey: ["health"] });
    },
    onError: (err) => {
      toast.danger("静音操作失败", {
        description: err instanceof Error ? err.message : String(err),
      });
    },
  });

  const handleToggleMute = () => {
    const isCurrentlyMuted = Boolean(live?.muted ?? health?.muted);
    muteMutation.mutate(isCurrentlyMuted ? 0 : 30);
  };

  const handleRefresh = async () => {
    setRefreshing(true);
    try {
      const freshLive = await sentinelApi.getLive(true);
      queryClient.setQueryData(["live"], freshLive);
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["intraday-batch"] }),
        queryClient.invalidateQueries({ queryKey: ["klines-batch"] }),
        queryClient.invalidateQueries({ queryKey: ["kline-single"] }),
        queryClient.invalidateQueries({ queryKey: ["health"] }),
      ]);
    } catch (err) {
      toast.danger("刷新行情数据失败", {
        description: err instanceof Error ? err.message : String(err),
      });
    } finally {
      setRefreshing(false);
    }
  };

  return (
    <div className="min-h-screen bg-background text-foreground">
      <TopNavbar
        live={live}
        health={health}
        sseStatus={sseStatus}
        isFetching={refreshing}
        isMuting={muteMutation.isPending}
        onToggleMute={handleToggleMute}
        onRefresh={() => {
          void handleRefresh();
        }}
      />
      <main className="mx-auto max-w-[1600px] px-4 py-4 sm:px-6">
        <Outlet />
      </main>
    </div>
  );
}

function RootComponent() {
  const { queryClient } = Route.useRouteContext();

  return (
    <RootDocument>
      <QueryClientProvider client={queryClient}>
        <ThemeProvider>
          <SseProvider>
            <Toast.Provider placement="top end" />
            <AppShell />
          </SseProvider>
        </ThemeProvider>
      </QueryClientProvider>
    </RootDocument>
  );
}

function RootDocument({ children }: Readonly<{ children: ReactNode }>) {
  return (
    <html lang="zh-CN" suppressHydrationWarning>
      <head>
        <HeadContent />
      </head>
      <body className="bg-background text-foreground antialiased">
        {children}
        <Scripts />
      </body>
    </html>
  );
}
