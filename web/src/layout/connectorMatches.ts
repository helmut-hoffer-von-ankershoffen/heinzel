// What the search of Settings finds besides pages and settings: the connectors. A plugin that connects something is
// found by its name, by what it connects and by the name of one of its settings or keys; an MCP server by its name,
// its address and the names of what it is given. Names only: no value is ever searched.
import type { SchemaClaudeScan, SchemaSettingInfo } from "@/api/client";
import { connects } from "./ConnectorsSection";
import type { JsonSchema } from "./settingSchema";
import { group, type SettingsNav } from "./settingsSections";

export type Server = SchemaClaudeScan["servers"][number];

/** `web-search` and `API_KEY` are found by the words a person types: "web search", "api key". */
const plain = (text: string) => text.toLowerCase().replace(/[-_\s]+/g, " ");

const has = (words: string[], text: string) => {
  const all = plain(text);
  return words.every((word) => all.includes(word));
};

const wordsOf = (needle: string) => plain(needle).split(" ").filter(Boolean);

export function foundPlugins(
  needle: string,
  connectors: SettingsNav["connectors"],
  settings: SchemaSettingInfo[],
): SettingsNav["connectors"] {
  const words = wordsOf(needle);
  if (!words.length) return [];
  return connectors.filter(
    (connector) =>
      has(words, `${connector.title} ${connector.plugin.summary} ${connects(connector).join(" ")}`) ||
      settings.some(
        (s) =>
          connector.groups.includes(group(s.section)) &&
          has(words, `${s.section}.${s.key} ${s.env} ${(s.json_schema as JsonSchema | null | undefined)?.title ?? ""}`),
      ),
  );
}

/** hz itself is in Claude's list too; it connects nothing to hz. The command line is left out: it may hold a secret. */
export function foundServers(needle: string, servers: Server[]): Server[] {
  const words = wordsOf(needle);
  if (!words.length) return [];
  return servers.filter(
    (server) =>
      server.status !== "self" &&
      has(
        words,
        `${server.name} MCP server ${server.host ?? ""} ${[...server.env_keys, ...server.header_keys].join(" ")}`,
      ),
  );
}
