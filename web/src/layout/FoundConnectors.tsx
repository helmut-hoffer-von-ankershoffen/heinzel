// The connectors the search of Settings found, above the settings; each opens where it is set up.
import { ChevronRight, Plug } from "lucide-react";
import { Button } from "@/components/ui/button";
import { t } from "@/i18n";
import { connects } from "./ConnectorsSection";
import { foundServers, type Server } from "./connectorMatches";
import { FROM_CLAUDE, useClaude } from "./FromClaudeSection";
import type { SettingsNav } from "./settingsSections";

/** The MCP servers that match; the list is read only while there are words. */
export function useFoundServers(needle: string) {
  const claude = useClaude(needle !== "");
  return { servers: foundServers(needle, claude.data?.servers ?? []), looking: needle !== "" && claude.isLoading };
}

type Props = {
  plugins: SettingsNav["connectors"];
  servers: Server[];
  onOpen: (section: string) => void;
};

export function FoundConnectors({ plugins, servers, onOpen }: Readonly<Props>) {
  if (!plugins.length && !servers.length) return null;
  const rows = [
    ...plugins.map((connector) => ({
      key: connector.id,
      section: connector.id,
      title: connector.title,
      says: [
        connector.plugin.enabled ? "" : t("plugins.disabled"),
        t("connectors.connects", { what: connects(connector).join(", ") }),
      ]
        .filter(Boolean)
        .join(" · "),
    })),
    ...servers.map((server) => ({
      key: server.id,
      section: FROM_CLAUDE,
      title: server.name,
      says: t("settings.foundServer"),
    })),
  ];
  return (
    <section aria-label={t("connectors.title")} className="mb-6">
      <h3 className="mb-1 text-ui font-medium">{t("connectors.title")}</h3>
      <ul className="divide-y divide-border overflow-hidden rounded-xl border border-border bg-card">
        {rows.map((row) => (
          <li key={row.key}>
            <Button
              type="button"
              variant="ghost"
              className="h-auto min-h-13 w-full justify-start gap-3 whitespace-normal rounded-none px-3 py-1.5 text-left"
              onClick={() => onOpen(row.section)}
            >
              <Plug aria-hidden className="size-(--icon) shrink-0 text-icon" />
              <span className="min-w-0 flex-1">
                <span className="block font-medium text-sm [overflow-wrap:anywhere]">{row.title}</span>{" "}
                <span className="block font-normal text-muted-foreground text-xs">{row.says}</span>
              </span>
              <ChevronRight aria-hidden className="shrink-0 text-icon" />
            </Button>
          </li>
        ))}
      </ul>
    </section>
  );
}
