// The real Settings dialog on fixed facts, opened at `?section=` (default: Updates), for the update channel (bead
// 51mra). `channel=stable|edge|main` is the saved channel, `env=1` sets it in the environment, `edge=rc|none|unknown`
// is what the edge channel takes today, `installed=rc` runs a release candidate, `fail=1` makes every save fail. Every save is kept in `window.hzWrites`.
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { Providers, queryClient } from "../src/app/providers";
import { SettingsDialog } from "../src/layout/SettingsDialog";
import { ThemeTokens } from "../src/layout/ThemeTokens";
import "../src/index.css";

const params = new URLSearchParams(window.location.search);
const section = params.get("section") ?? "updates";
const failing = params.get("fail") === "1";
const edge = params.get("edge") ?? "none";
let channel = params.get("channel") ?? "stable";
const writes: string[][] = [];
Object.assign(window, { hzWrites: writes });

const LABELS = {
  stable: "Stable (recommended)",
  edge: "Edge (newest release candidate)",
  main: "The main branch (newest commit)",
};
const setting = (key: string, value: unknown, json_schema: object, extra: object = {}) => ({
  section: "hz",
  key,
  value,
  default: value,
  source: "default",
  env: `HZ_${key.toUpperCase()}`,
  description: (json_schema as { description?: string }).description ?? key,
  json_schema,
  ...extra,
});
const config = () => ({
  files: [{ scope: "user", path: "/home/fixture/.config/hz/config.toml", exists: true }],
  can_reveal: false,
  file_manager: "Finder",
  settings: [
    setting("auto_update", true, { type: "boolean", title: "Update automatically", "x-live": true }),
    setting(
      "update_channel",
      channel,
      {
        type: "string",
        enum: ["stable", "beta", "edge", "main"],
        default: "stable",
        title: "Update channel",
        description:
          "What updating moves to. Stable has passed the full tests. Edge is the newest release candidate, sooner " +
          "and less tested, or stable when that is newer.",
        "x-live": true,
        "x-labels": LABELS,
      },
      {
        default: "stable",
        source: params.get("env") === "1" ? "env" : channel === "stable" ? "default" : "user",
        env: "HZ_UPDATE_CHANNEL",
      },
    ),
  ],
});
const EDGE = {
  rc: { edge: "0.9.95rc1", edge_candidate: true, beta: "0.9.94" },
  none: { edge: "0.9.94", edge_candidate: false, beta: "0.9.94" },
  unknown: { edge: null, edge_candidate: false, beta: null },
}[edge];
const INSTALLED =
  params.get("installed") === "rc"
    ? { installed: "0.9.95rc1", installed_candidate: true, installed_ahead: true }
    : { installed: "0.9.92", installed_candidate: false, installed_ahead: false };
const themes = (window as unknown as { hzFixtureThemes?: object }).hzFixtureThemes;

window.fetch = async (input: RequestInfo | URL, init?: RequestInit): Promise<Response> => {
  const request = input instanceof Request ? input : new Request(input, init);
  const url = new URL(request.url);
  const path = url.pathname;
  if (path === "/api/system/config/show") return Response.json(config());
  if (path === "/api/system/config/set") {
    const key = url.searchParams.get("key") ?? "";
    const value = url.searchParams.get("value") ?? "";
    writes.push([key, value]);
    if (failing) return Response.json({ error: "The configuration file could not be written." }, { status: 500 });
    if (key === "hz.update_channel") channel = value;
    return Response.json("/home/fixture/.config/hz/config.toml");
  }
  if (path === "/api/system/channel")
    return Response.json({
      channel,
      changed: false,
      statement: `You are on ${channel}.`,
      ...EDGE,
      ...INSTALLED,
    });
  if (path === "/api/system/expert") return Response.json({ expert: false, operations: {}, next: [] });
  if (path === "/api/system/ui/views" || path === "/api/system/ui/navigation") return Response.json([]);
  if (path === "/api/system/plugin/list") return Response.json([]);
  if (path === "/api/auto-update") return Response.json({ enabled: true, development: null, held: null, by_hand: [] });
  if (path === "/api/system/theme/list" && themes) return Response.json(themes);
  if (path === "/api/system/theme/signals") return Response.json({ daypart: "day", weather: null, refresh: 3600 });
  if (path === "/api/lifecycle") return Response.json({ instance: "fixture", version: "0.9.92", restartable: true });
  return Response.json({ error: `the fixture has no answer for ${path}` }, { status: 404 });
};

sessionStorage.setItem("hz.token", "fixture-session");
const root = document.getElementById("root");
if (!root) throw new Error("Missing fixture root");
createRoot(root).render(
  <Providers client={queryClient()}>
    <MemoryRouter>
      <ThemeTokens />
      <SettingsDialog section={section} initialQuery="" onSection={() => {}} onClose={() => {}} />
    </MemoryRouter>
  </Providers>,
);
