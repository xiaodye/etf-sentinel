import { createFileRoute } from "@tanstack/react-router";
import { SettingsPanel } from "../components/SettingsPanel";

export const Route = createFileRoute("/settings")({
  component: SettingsPage,
});

function SettingsPage() {
  return (
    <section className="space-y-4">
      <SettingsPanel />
    </section>
  );
}
