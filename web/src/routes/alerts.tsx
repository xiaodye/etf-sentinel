import { createFileRoute } from "@tanstack/react-router";
import { AlertTimeline, type AlertLevelFilter } from "../components/AlertTimeline";

const VALID_LEVELS: ReadonlySet<string> = new Set(["STRONG", "WARN", "HEALTH"]);

interface AlertsSearchParams {
  level?: Exclude<AlertLevelFilter, "">;
}

export const Route = createFileRoute("/alerts")({
  validateSearch: (search: Record<string, unknown>): AlertsSearchParams => {
    const level =
      typeof search.level === "string" && VALID_LEVELS.has(search.level)
        ? (search.level as Exclude<AlertLevelFilter, "">)
        : undefined;
    return level ? { level } : {};
  },
  component: AlertsTimelinePage,
});

function AlertsTimelinePage() {
  const search = Route.useSearch();
  const navigate = Route.useNavigate();
  const level: AlertLevelFilter = search.level || "";

  const handleChangeLevel = (next: AlertLevelFilter) => {
    void navigate({
      search: next ? { level: next } : {},
      replace: true,
    });
  };

  return (
    <section className="space-y-4">
      <AlertTimeline level={level} onChangeLevel={handleChangeLevel} />
    </section>
  );
}
