// The connectors the search of Settings found, above the settings: what each is, how it stands, and its page behind it.
import { ChevronRight, KeyRound, Plug } from "lucide-react";
import type { ReactNode } from "react";
import type { SchemaAccessOption, SchemaConnector, SchemaSearchStanding, SchemaSettingInfo } from "@/api/client";
import { useAiAccess, useConnectorReport, usePluginSearch, useWebSearchStanding } from "@/api/queries";
import { Button } from "@/components/ui/button";
import { checking, isOff, type ToolPlace, usable, useToolPlaces } from "@/heinzel/places/places";
import { type MessageKey, t } from "@/i18n";
import {
  type Connector,
  connectedKinds,
  foundConnectors,
  foundKeys,
  foundPlaces,
  foundServers,
  type Offer,
  offeredPlugins,
  takesSearchKey,
} from "./connectorSearch";
import { FROM_CLAUDE, useClaude } from "./FromClaudeSection";
import { CONNECTORS, PLUGINS } from "./settingsSections";

/** What a page shows first when it was opened from here: an AI's set-up, or what its own search is about. */
export type Aim = { ai?: string; find?: string; setting?: string };

const STATES: Partial<Record<SchemaConnector["state"], MessageKey>> = {
  connected: "settings.found.ready",
  "not-signed-in": "settings.found.signIn",
  "not-bound": "settings.found.unused",
  attention: "settings.found.attention",
};

function searchLine(now: SchemaSearchStanding | undefined): string {
  if (!now?.service) return "";
  if (now.key === "missing") return t("settings.found.needsKey");
  if (!now.left) return t("settings.found.usedUp");
  return t(now.left === 1 ? "settings.found.searchLeft" : "settings.found.searchesLeft", {
    left: now.left.toLocaleString("en"),
  });
}

function pluginLine(connector: Connector, provider: SchemaConnector | undefined, now?: SchemaSearchStanding): string {
  if (!connector.plugin.enabled) return t("places.off");
  const state = provider && STATES[provider.state];
  return (
    (takesSearchKey(connector) && provider?.state !== "not-bound" ? searchLine(now) : "") ||
    (state ? t(state) : t("connectors.connects", { what: connectedKinds(connector).join(", ") }))
  );
}

function placeLine(place: ToolPlace): string {
  if (checking(place)) return t("places.checking");
  if (isOff(place)) return t("places.off");
  if (place.last_fault) return t("settings.found.attention");
  if (usable(place)) return t("settings.found.ready");
  if (place.state === "expired") return t("settings.found.signInAgain");
  if (place.state === "in-claude") return t("places.inClaude");
  return t(place.state === "sign-in" ? "settings.found.signIn" : "places.otherWay");
}

function Line({ mark, title, says, onOpen }: { mark: ReactNode; title: string; says: string; onOpen: () => void }) {
  return (
    <li>
      <Button
        type="button"
        variant="ghost"
        className="h-auto min-h-13 w-full justify-start gap-3 whitespace-normal rounded-none px-2.5 py-1.5"
        onClick={onOpen}
      >
        <span
          aria-hidden
          className="grid size-9 shrink-0 place-items-center rounded-lg border border-border bg-background font-semibold text-sm [&_svg]:size-(--icon) [&_svg]:text-icon"
        >
          {mark}
        </span>
        <span className="min-w-0 flex-1 text-left">
          <span className="block truncate font-medium text-sm">{title}</span>{" "}
          <span className="block font-normal text-muted-foreground text-xs">{says}</span>
        </span>
        <ChevronRight aria-hidden className="text-icon" />
      </Button>
    </li>
  );
}

/** A plugin this Mac doesn't have; "Add it" only where a catalogue has it. */
function Offered({ offer, onOpen }: { offer: Offer; onOpen: (section: string, aim: Aim) => void }) {
  const { data, isPending } = usePluginSearch(offer.name);
  const there = data?.plugins.some((plugin) => plugin.short_name === offer.name);
  return (
    <li className="flex min-h-13 items-center gap-3 px-2.5 py-1.5 text-sm">
      <span
        aria-hidden
        className="grid size-9 shrink-0 place-items-center rounded-lg border border-border border-dashed bg-background [&_svg]:size-(--icon) [&_svg]:text-icon"
      >
        <Plug />
      </span>
      <p className="min-w-0 flex-1">
        {t("settings.found.plugin", { name: offer.title })}
        {!isPending && !there && ` ${t("settings.found.notYet")}`}
      </p>
      {there && (
        <Button type="button" size="sm" variant="outline" onClick={() => onOpen(PLUGINS, { find: offer.name })}>
          {t("settings.found.add")}
        </Button>
      )}
    </li>
  );
}

/** What `needle` finds of the connectors; nothing is asked while there are no words. */
export function useFoundConnectors(
  needle: string,
  connectors: readonly Connector[],
  loading: boolean,
  settings: readonly SchemaSettingInfo[],
) {
  const on = needle !== "";
  const providers = useConnectorReport(on).data?.connectors ?? [];
  const access = useAiAccess(on);
  const places = useToolPlaces(undefined, on);
  const claude = useClaude(on);
  const plugins = on ? foundConnectors(needle, connectors, providers, settings) : [];
  const ais: SchemaAccessOption[] = on ? foundKeys(needle, access.data?.options ?? []) : [];
  // One server is one row: its place says more than Claude's list, which knows its address and its keys.
  const all = places.data?.places ?? [];
  const listed = on ? foundServers(needle, claude.data?.servers ?? []) : [];
  const byWords = on ? foundPlaces(needle, all) : [];
  const servers = all.filter((place) => byWords.includes(place) || listed.some(({ name }) => name === place.name));
  const others = listed.filter(({ name }) => !all.some((place) => place.name === name));
  const offers = on && !loading ? offeredPlugins(needle, connectors) : [];
  const count = plugins.length + ais.length + servers.length + others.length + offers.length;
  // A list that is still on its way: "nothing" would be wrong, and "brave" would seem to be only a setting.
  const looking = on && (loading || places.isPending || claude.isLoading);
  return { plugins, ais, servers, others, offers, providers, count, looking };
}

export function SettingsFound({
  found,
  onOpen,
}: {
  found: ReturnType<typeof useFoundConnectors>;
  onOpen: (section: string, aim?: Aim) => void;
}) {
  const { plugins, ais, servers, others, offers, providers, count, looking } = found;
  const standing = useWebSearchStanding(plugins.some(takesSearchKey));
  if (!count && !looking) return null;
  return (
    <section aria-label={t("connectors.title")} className="mb-6">
      <h3 className="mb-1 text-ui font-medium">{t("connectors.title")}</h3>
      {looking && !count && (
        <p role="status" className="py-1.5 text-muted-foreground text-sm">
          {t("connectors.loading")}
        </p>
      )}
      <ul className="divide-y divide-border overflow-hidden rounded-xl border border-border bg-card empty:hidden">
        {plugins.map((connector) => (
          <Line
            key={connector.id}
            mark={<Plug />}
            title={connector.title}
            says={pluginLine(
              connector,
              providers.find((it) => it.distribution === connector.plugin.distribution),
              standing.data,
            )}
            onOpen={() => onOpen(connector.id)}
          />
        ))}
        {ais.map((option) => (
          <Line
            key={option.name}
            mark={<KeyRound />}
            title={option.title}
            says={t(option.key === "kept" ? "settings.found.ready" : "settings.found.needsKey")}
            onOpen={() => onOpen("ai", { ai: option.name })}
          />
        ))}
        {servers.map((place) => (
          <Line
            key={place.place}
            mark={place.letter}
            title={place.name}
            says={placeLine(place)}
            onOpen={() => onOpen(CONNECTORS, { find: place.name })}
          />
        ))}
        {others.map((server) => (
          <Line
            key={server.id}
            mark={<Plug />}
            title={server.name}
            says={t("settings.foundServer")}
            onOpen={() => onOpen(FROM_CLAUDE)}
          />
        ))}
        {offers.map((offer) => (
          <Offered key={offer.name} offer={offer} onOpen={onOpen} />
        ))}
      </ul>
    </section>
  );
}
