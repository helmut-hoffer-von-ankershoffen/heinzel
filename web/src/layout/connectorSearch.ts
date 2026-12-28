// What the search of Settings finds besides pages and settings: every connector, whether a plugin or an MCP server, and
// every AI that takes a key. People look for the service ("brave"), for what it is about ("mail") or for what they hold
// in the hand ("API key", "Schlüssel"), never for the page it is on.
import type { SchemaAccessOption, SchemaClaudeScan, SchemaConnector, SchemaSettingInfo } from "@/api/client";
import type { ToolPlace } from "@/heinzel/places/places";
import type { JsonSchema } from "./settingSchema";
import { group, type SettingsNav } from "./settingsSections";

/** The section of a link that means "where the key of the search service goes", whichever plugin it is. */
export const WEB_SEARCH = "web-search";

export type Connector = SettingsNav["connectors"][number];
export type FoundServer = SchemaClaudeScan["servers"][number];

const KEY = "key api-key apikey token schlüssel api-schlüssel";
const SIGN_IN = "sign in sign-in login account anmelden anmeldung konto";
/** What people call what a connector is about, in the two languages they search in. */
const CALLED: [about: RegExp, words: string][] = [
  [/web-search|\bsearch(es)? the web/, "web search internet suche websuche suchen im web"],
  [/mail/, "mail email e-mail post"],
  [/calendar/, "calendar kalender termine"],
  [/document|\bfiles?\b|\bpages?\b/, "documents files dokumente dateien"],
  [/tracker|\bissues?\b|\btasks?\b/, "tracker tasks issues aufgaben"],
  [/\bchat\b|\bmessages?\b/, "chat messages nachrichten"],
  [/meeting/, "meetings besprechungen"],
];

/** `github:tracker` → `tracker`: what a plugin connects. */
export const connectedKinds = ({ plugin }: Pick<Connector, "plugin">): string[] => [
  ...new Set((plugin.capabilities ?? []).map((capability) => capability.split(":").at(-1) ?? capability)),
];

const means = (text: string, needle: string) => {
  const all = text.toLowerCase();
  const called = CALLED.filter(([about]) => about.test(all)).map(([, words]) => words);
  const whole = [all, ...called].join(" ");
  return needle
    .split(/\s+/)
    .filter(Boolean)
    .every((word) => whole.includes(word));
};

/** Whether `text`, the names of settings, keys or addresses, has every word: `API_KEY` is found by "api key". Names
 * only: no value is ever searched. */
const names = (text: string, needle: string) => {
  const plain = (words: string) => words.toLowerCase().replace(/[-_\s]+/g, " ");
  const all = plain(text);
  return plain(needle)
    .split(" ")
    .filter(Boolean)
    .every((word) => all.includes(word));
};

export const takesSearchKey = (connector: Connector): boolean =>
  connector.plugin.enabled && connectedKinds(connector).includes(WEB_SEARCH);

/** `providers`: the report of the connectors, once it is there; it says which of them have a sign-in. */
export const foundConnectors = (
  needle: string,
  connectors: readonly Connector[],
  providers: readonly SchemaConnector[],
  settings: readonly SchemaSettingInfo[],
): Connector[] =>
  connectors.filter((connector) => {
    const { distribution, summary } = connector.plugin;
    const signsIn = providers.some((it) => it.distribution === distribution && (it.sign_in || it.login));
    const holds = [takesSearchKey(connector) ? KEY : "", signsIn ? SIGN_IN : ""];
    return (
      means(`${connector.title} ${summary} ${connectedKinds(connector).join(" ")} ${holds.join(" ")}`, needle) ||
      settings.some(
        ({ section, key, env, json_schema }) =>
          connector.groups.includes(group(section)) &&
          names(`${section}.${key} ${env} ${(json_schema as JsonSchema | null | undefined)?.title ?? ""}`, needle),
      )
    );
  });

/** The MCP servers of Claude's settings by their name, their address and the names of what they are given. hz itself is
 * in that list too and connects nothing; the command line is left out, as it may hold a secret. */
export const foundServers = (needle: string, servers: readonly FoundServer[]): FoundServer[] =>
  servers.filter(
    ({ name, status, host, env_keys, header_keys }) =>
      status !== "self" && names(`${name} MCP server ${host ?? ""} ${[...env_keys, ...header_keys].join(" ")}`, needle),
  );

export const foundPlaces = (needle: string, places: readonly ToolPlace[]): ToolPlace[] =>
  places.filter(({ name, about, state }) => {
    const signsIn = state === "signed-in" || state === "sign-in" || state === "expired";
    return means(`${name} ${about} mcp ${signsIn ? SIGN_IN : ""}`, needle);
  });

/** The AIs whose key is typed in here. */
export const foundKeys = (needle: string, options: readonly SchemaAccessOption[]): SchemaAccessOption[] =>
  options.filter(
    (option) =>
      option.setup === "plugin-model" &&
      option.key != null &&
      means(`${option.title} ${option.goes_to ?? ""} ai ki ${KEY}`, needle),
  );

/** The plugins hz itself speaks of before they are installed (ADR 0226). */
const OFFERED = [{ name: "brave", title: "Brave Search", about: "brave web-search" }];
export type Offer = (typeof OFFERED)[number];

/** Those meant by `needle` that this Mac doesn't have. The word key alone means none of them. */
export const offeredPlugins = (needle: string, installed: readonly { id: string }[]): Offer[] =>
  OFFERED.filter(
    ({ name, about }) =>
      !installed.some(({ id }) => id === name) && means(`${about} ${KEY}`, needle) && !means(KEY, needle),
  );
