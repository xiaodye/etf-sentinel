import type { ReactNode } from "react";
import { QueryClient, QueryClientProvider, useQuery } from "@tanstack/react-query";
import {
  HeadContent,
  Outlet,
  Scripts,
  createRootRouteWithContext,
} from "@tanstack/react-router";
import { Toast } from "@heroui/react";
import { TopNavbar } from "../components/TopNavbar";
import { sentinelApi } from "../lib/api";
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
  const {
    data: health,
    isFetching,
    refetch,
  } = useQuery({
    queryKey: ["health"],
    queryFn: sentinelApi.getHealth,
    refetchInterval: 15_000,
  });

  return (
    <div className="min-h-screen bg-background text-foreground">
      <TopNavbar
        health={health}
        isFetching={isFetching}
        onRefresh={() => {
          void refetch();
        }}
      />
      <main className="mx-auto max-w-[1600px] px-4 py-5 sm:px-6">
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
          <Toast.Provider placement="top end" />
          <AppShell />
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
