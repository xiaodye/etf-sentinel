import { createFileRoute } from "@tanstack/react-router";
import { ShareFlowPanel } from "../components/ShareFlowPanel";
import { useTheme } from "../lib/theme";

export const Route = createFileRoute("/shares")({
  component: SharesReviewPage,
});

function SharesReviewPage() {
  const { isDark } = useTheme();
  return (
    <section className="space-y-4">
      <ShareFlowPanel isDark={isDark} />
    </section>
  );
}
