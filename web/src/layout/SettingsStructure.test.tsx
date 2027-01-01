import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import type { SchemaConfigReport, SchemaNavEntry, SchemaPluginInfo } from "@/api/client";
import { keys } from "@/api/keys";
import type { ViewProps } from "@/plugins/Views";
import { config, shell } from "@/test/fixtures";
import { expectAccessible, mockApi } from "@/test/render";
import { renderAt } from "@/test/renderApp";
import { ACTIVATION_STORAGE_KEY, RECEIPT_STORAGE_KEY } from "./pluginActivation";
import { toToml } from "./settingSchema";
import { displayName, inWords, PAGES, pageOf, settingsNav } from "./settingsSections";

const plugin = (overrides: Partial<SchemaPluginInfo>): SchemaPluginInfo =>
  ({
    distribution: `heinzel-${overrides.name}`,
    version: "0.3.0",
    modules: [overrides.name ?? ""],
    summary: "",
    source_kind: "git",
    source_url: null,
    revision: null,
    homepage: null,
    first_party: true,
    enabled: true,
    error: null,
    layers: [],
    capabilities: [],
    playbooks: [],
    themes: [],
    kinds: [],
    ...overrides,
  }) as SchemaPluginInfo;

const github = plugin({
  name: "github",
  summary: "Read pull requests and issues from GitHub: the code-host and tracker capabilities.",
  capabilities: ["github:code-host", "github:tracker"],
  kinds: ["connector"],
});
const clock = plugin({
  name: "clock",
  summary: "World clock: what time it is for everyone on the team.",
  kinds: ["capability"],
});
const clockNav: SchemaNavEntry = {
  id: "clock:main",
  module: "clock",
  plugin: "heinzel-clock",
  title: "World clock",
  icon: "globe",
  declared: true,
  order: 900,
  settings: { group: "preferences", sections: ["clock"] },
  sidebar: null,
};

const zonesSchema = {
  type: "array",
  title: "Zones",
  items: {
    type: "object",
    title: "Zone",
    required: ["name"],
    properties: {
      name: { type: "string", title: "Name", format: "iana-timezone" },
      hours: {
        type: "array",
        title: "Hours",
        default: [9, 18],
        minItems: 2,
        maxItems: 2,
        prefixItems: [
          { type: "integer", minimum: 0, maximum: 24 },
          { type: "integer", minimum: 0, maximum: 24 },
        ],
      },
    },
  },
};

const report: SchemaConfigReport = {
  ...config,
  files: [
    { scope: "site", path: "/etc/hz/hz.toml", exists: false },
    { scope: "user", path: "/home/mira/.config/hz/hz.toml", exists: true },
  ],
  settings: [
    ...config.settings,
    {
      section: "hz",
      key: "auto_update",
      value: true,
      default: true,
      source: "default",
      env: "HZ_AUTO_UPDATE",
      description:
        "Installs new versions of hz and its plugins by itself, after a 30-second warning you can postpone; never during a chat answer or a running job.",
      json_schema: {
        type: "boolean",
        title: "Automatic updates",
        default: true,
        "x-live": true,
      },
    },
    {
      section: "github",
      key: "api_url",
      value: "https://api.github.com",
      default: "https://api.github.com",
      source: "default",
      env: "HZ_GITHUB__API_URL",
      description: "Where the GitHub API is.",
    },
    {
      section: "capabilities",
      key: "tracker",
      value: "github",
      default: null,
      source: "user",
      env: "HZ_CAPABILITIES__TRACKER",
      description: "Adapter that serves `tracker`.",
    },
    {
      section: "clock",
      key: "zones",
      value: [{ name: "Europe/Berlin", hours: [9, 18] }, "America/New_York"],
      default: [],
      source: "user",
      env: "HZ_CLOCK__ZONES",
      description: "The team's time zones.",
      section_title: "[clock]",
      json_schema: zonesSchema,
    },
    {
      section: "clock",
      key: "working_hours",
      value: [8, 16],
      default: null,
      source: "user",
      env: "HZ_CLOCK__WORKING_HOURS",
      description: "Deprecated: the hours of every zone given by name only.",
      json_schema: {
        anyOf: [{ type: "array" }, { type: "null" }],
        deprecated: true,
      },
    },
  ],
};

const answers = {
  ...shell,
  "/api/system/config/show": report,
  "/api/system/plugin/list": [github, clock],
  "/api/system/ui/navigation": [clockNav],
  "/api/system/capability/list": {
    capabilities: [
      {
        name: "tracker",
        summary: "Issues",
        modes: ["read"],
        bound: "github",
      },
    ],
    adapters: [],
    uses: [],
  },
  "/api/system/config/set": "/home/mira/.config/hz/hz.toml",
  "/api/system/config/set-many": "/home/mira/.config/hz/hz.toml",
  "/api/system/config/reveal": {
    scope: "user",
    path: "/home/mira/.config/hz/hz.toml",
    supported: true,
    opened: true,
    message: "Opened",
  },
};

/** A restartable server so these tests cover the real confirmation and verification flow. */
const answersWithRestart = (restartable = true) => {
  let instance = "settings-before";
  return {
    ...answers,
    "/api/lifecycle": () => ({ instance, version: "0.7.4", restartable }),
    "/api/restart": () => {
      const retiring = instance;
      instance = `${instance}-next`;
      return { restarting: true, instance: retiring };
    },
    "/api/lifecycle/verify": () => ({
      instance,
      version: "0.7.4",
      matches: true,
      mismatched: [],
    }),
  };
};

async function confirmSettingsApply(user: ReturnType<typeof userEvent.setup>) {
  await user.click(await screen.findByRole("button", { name: "Restart now" }));
}

/** The value of the last `config set`, or of the last change in a `config set-many` (KEY=VALUE). */
const lastSet = (calls: Request[]) => {
  const last = calls.filter((call) => call.url.includes("/system/config/set")).at(-1);
  if (!last) return null;
  const url = new URL(last.url);
  if (!url.pathname.endsWith("/set-many")) return url.searchParams.get("value");
  const change = url.searchParams.getAll("assign").at(-1);
  return change === undefined ? null : change.slice(change.indexOf("=") + 1);
};

describe("Settings: Preferences, What Heinzels use, This computer", () => {
  it("switches off what a Heinzel can do on a page of its own, which the search finds by everyday words", async () => {
    const user = userEvent.setup();
    const can = [
      ["heinzel_steps", "Steps while a Heinzel works"],
      ["heinzel_things", "Files and photos in a chat"],
      ["heinzel_hands", "Commands on this Mac"],
      ["heinzel_hands_network", "Web access for commands"],
      ["heinzel_voice", "Speak instead of typing"],
      ["native_widgets", "Widgets from your Heinzels"],
      ["wake_rules", "Tasks that run on a trigger"],
      ["home_and_work", "Places you name"],
      ["work_sessions", "Work sessions"],
      ["heinzel_profile", "Heinzels go by my profile"],
    ].map(([key = "", title]) => ({
      ...{ section: "hz", key, value: true, default: true, source: "default", env: `HZ_${key.toUpperCase()}` },
      ...{ description: "What it is.", json_schema: { type: "boolean", title, default: true, "x-live": true } },
    }));
    const { calls } = mockApi({
      ...answers,
      "/api/system/config/show": { ...report, settings: [...report.settings, ...can] },
    });
    const { container } = renderAt("/doctor?settings=heinzels");
    for (const { json_schema: named } of can)
      expect(await screen.findByRole("switch", { name: named.title })).toBeChecked();
    expect(screen.getAllByRole("switch")).toHaveLength(can.length);
    await expectAccessible(container);
    await user.click(screen.getByRole("switch", { name: "Commands on this Mac" }));
    await waitFor(() => expect(lastSet(calls)).toBe("false"));
    expect(new URL(calls.filter((call) => call.url.includes("/config/set")).at(-1)?.url ?? "").search).toContain(
      "hz.heinzel_hands",
    );
    for (const word of ["screenshot", "photos", "shell", "commands", "microphone", "voice", "speak"]) {
      const search = screen.getByRole("searchbox");
      await user.clear(search);
      await user.type(search, word);
      // Once in the list of pages, once in what was found.
      await waitFor(() => expect(screen.getAllByRole("button", { name: "Heinzels" })).toHaveLength(2));
    }
  });

  it("lets a person say on the page of the Heinzels that they learn no skills by themselves", async () => {
    const user = userEvent.setup();
    const learn = {
      ...{ section: "heinzel", section_title: "Contracts", key: "learn_skills", value: true, default: true },
      ...{ source: "default", env: "HZ_HEINZEL__LEARN_SKILLS", description: "What it is." },
      json_schema: { type: "boolean", title: "Make skills from what you say", default: true, "x-live": true },
    };
    const { calls } = mockApi({
      ...answers,
      "/api/system/config/show": { ...report, settings: [...report.settings, learn] },
    });
    renderAt("/doctor?settings=heinzels");
    const group = await screen.findByRole("region", { name: "Skills" });
    const its = within(group).getByRole("switch", { name: "Make skills from what you say" });
    expect(its).toBeChecked();
    expect(screen.queryByRole("region", { name: "Contracts" })).toBeNull();
    await user.click(its);
    await waitFor(() => expect(lastSet(calls)).toBe("false"));
  });

  it("has one switch for the meeting countdown, first among its other choices and below who you are", async () => {
    const user = userEvent.setup();
    const setting = (section: string, key: string, title: string, section_title?: string) => ({
      ...{ section, key, value: true, default: true, source: "default", env: "HZ", section_title },
      ...{ description: "What it is.", json_schema: { type: "boolean", title, default: true, "x-live": true } },
    });
    const { calls } = mockApi({
      ...answers,
      "/api/system/config/show": {
        ...report,
        settings: [
          ...report.settings,
          setting("hz", "attention_countdown", "Meeting countdown"),
          setting("org.countdown", "hide_titles", "Hide titles in the pop-up", "Meeting countdown"),
        ],
      },
    });
    const { container } = renderAt("/doctor?settings=you");
    const countdown = await screen.findByRole("region", { name: "Meeting countdown" });
    expect(within(countdown).getAllByRole("switch")).toEqual([
      within(countdown).getByRole("switch", { name: "Meeting countdown" }),
      within(countdown).getByRole("switch", { name: "Hide titles in the pop-up" }),
    ]);
    const profile = screen.getByRole("region", { name: "Org" });
    expect(profile.compareDocumentPosition(countdown) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    await expectAccessible(container);
    await user.click(within(countdown).getByRole("switch", { name: "Meeting countdown" }));
    await waitFor(() => expect(lastSet(calls)).toBe("false"));
    expect(new URL(calls.filter((call) => call.url.includes("/config/set")).at(-1)?.url ?? "").search).toContain(
      "hz.attention_countdown",
    );
  });

  it("lists every module with settings under Preferences, and connectors and plugins under What Heinzels use", async () => {
    mockApi(answers);
    const { container } = renderAt("/doctor?settings=hz");
    const nav = await screen.findByRole("navigation", { name: "Settings" });
    for (const name of [
      "Appearance",
      "Browser",
      "World clock",
      "Notifications",
      "AI",
      "Heinzels",
      "Connectors",
      "Plugins",
      "Skills",
      "You",
      "Team",
      "Background service",
      "Configuration files",
      "From Claude",
      "Updates",
      "System",
    ]) {
      expect(await within(nav).findByRole("button", { name })).toBeInTheDocument();
    }
    await waitFor(() => expect(within(nav).queryByRole("button", { name: /github/i })).not.toBeInTheDocument());
    const names = within(nav)
      .getAllByRole("button")
      .map((button) => button.textContent);
    expect(names.slice(0, 4)).toEqual(["All settings", "Appearance", "Browser", "Notifications"]);
    // Every entry has its own icon, never a shared generic one, and AI is only under What Heinzels use.
    expect(names.filter((name) => name === "AI")).toHaveLength(1);
    expect(within(nav).queryByRole("button", { name: "General" })).not.toBeInTheDocument();
    expect(within(nav).queryByRole("button", { name: /weather/i })).not.toBeInTheDocument();
    expect(
      within(nav)
        .getAllByRole("button")
        .every((button) => button.querySelector("svg")),
    ).toBe(true);
    // Each entry has an icon of its own: only Plugins wears the puzzle piece.
    expect(new Set(PAGES.map((page) => page.icon)).size).toBe(PAGES.length);
    // Connectors have their settings on their cards; the [capabilities] table is there too.
    expect(within(nav).queryByRole("button", { name: "Capabilities" })).not.toBeInTheDocument();
    await expectAccessible(container);
  });

  it("heads a plugin module's settings with where they come from, as its row under Plugins does", async () => {
    const sourced = {
      ...clock,
      summary: "What time it is for everyone on the team: a Heinzelmännchen plugin.",
      source_url: "https://github.com/helmut-hoffer-von-ankershoffen/heinzel/tree/v0.3.0/plugins/heinzel-clock",
    };
    mockApi({
      ...answers,
      "/api/system/plugin/list": [github, sourced],
      "/api/system/plugin/search": { plugins: [], warnings: [] },
    });
    const user = userEvent.setup();
    const { container } = renderAt("/doctor?settings=clock");
    const nav = await screen.findByRole("navigation", { name: "Settings" });
    expect(await within(nav).findByRole("button", { name: "World clock" })).toHaveAttribute("aria-current", "page");
    const plugin = await screen.findByTitle("Show it under Plugins");
    const header = (plugin.closest("div") as HTMLElement).parentElement as HTMLElement;
    expect(within(header).getByTitle("Capability: hz clock")).toBeInTheDocument();
    expect(header).toHaveTextContent("First-party");
    expect(header).toHaveTextContent("v0.3.0");
    expect(
      within(header).getByRole("link", {
        name: "Open github.com/helmut-hoffer-von-ankershoffen/heinzel",
      }),
    ).toHaveAttribute("href", sourced.source_url);
    expect(screen.getByText("What time it is for everyone on the team.")).toBeInTheDocument();
    await expectAccessible(container);
    await user.click(plugin);
    expect(within(nav).getByRole("button", { name: "Plugins" })).toHaveAttribute("aria-current", "page");
  });

  it("turns a dynamically contributed plugin section marker into a readable heading", async () => {
    mockApi(answers);
    renderAt("/doctor?settings=clock");

    const dialog = await screen.findByRole("dialog", { name: "Settings" });
    expect(await within(dialog).findByRole("heading", { name: "Clock" })).toBeInTheDocument();
    expect(within(dialog).queryByText(/Configuration section:/)).not.toBeInTheDocument();
    expect(within(dialog).queryByText("[clock]")).not.toBeInTheDocument();
    expect(within(dialog).queryByRole("heading", { name: "[clock]" })).not.toBeInTheDocument();
    expect(within(dialog).getByRole("group", { name: "Zones" })).toBeInTheDocument();
  });

  it.each(["plugins", "connectors"])("offers pending plugin activation in %s settings", async (section) => {
    mockApi({
      ...answers,
      "/api/system/plugin/pending": {
        changes: [
          {
            change: "installed",
            distribution: "heinzel-google",
            version: "0.1.0",
          },
        ],
      },
    });
    renderAt(`/doctor?settings=${section}`);

    const dialog = await screen.findByRole("dialog", {
      name: "Settings",
    });
    expect(
      await within(dialog).findByRole("heading", {
        name: "Plugin changes need a restart",
      }),
    ).toBeVisible();
    expect(within(dialog).getByText("heinzel-google was installed")).toBeVisible();
    expect(within(dialog).getByRole("button", { name: "Restart now" })).toBeVisible();
    expect(within(dialog).queryByRole("alertdialog")).not.toBeInTheDocument();
  });

  it("defers to a recorded install instead of offering a fresh restart in Connectors", async () => {
    sessionStorage.setItem(RECEIPT_STORAGE_KEY, "existing-operation");
    try {
      mockApi({
        ...answers,
        "/api/system/plugin/pending": {
          changes: [
            {
              change: "installed",
              distribution: "heinzel-google",
              version: "0.1.0",
            },
          ],
        },
      });
      renderAt("/doctor?settings=connectors");
      const dialog = await screen.findByRole("dialog", {
        name: "Settings",
      });
      expect(await within(dialog).findByText("Finish the current change in Plugins before restarting.")).toBeVisible();
      expect(
        within(dialog).queryByRole("button", {
          name: "Restart now",
        }),
      ).toBeNull();
    } finally {
      sessionStorage.removeItem(RECEIPT_STORAGE_KEY);
    }
  });

  it("keeps one plugin restart observer when switching Settings sections", async () => {
    let running = { instance: "old", version: "0.9.23", restartable: true };
    const { calls } = mockApi({
      ...answers,
      "/api/system/plugin/pending": {
        changes: [
          {
            change: "installed",
            distribution: "heinzel-google",
            version: "0.1.0",
          },
        ],
      },
      "/api/heinzel/tool-places": { places: [], hidden: [], machine: "Mac mini", here: true },
      "/api/lifecycle": () => running,
      "/api/restart": () => {
        expect(JSON.parse(sessionStorage.getItem(ACTIVATION_STORAGE_KEY) ?? "null")).toEqual({
          acknowledged: false,
          observation: {
            retired: ["old"],
            version: "0.9.23",
            settings: [],
          },
        });
        return { restarting: true, instance: "old" };
      },
      "/api/lifecycle/verify": () => ({
        ...running,
        matches: true,
        mismatched: [],
      }),
    });
    const user = userEvent.setup();
    renderAt("/doctor?settings=plugins");
    const dialog = await screen.findByRole("dialog", { name: "Settings" });
    await user.click(
      await within(dialog).findByRole("button", {
        name: "Restart now",
      }),
    );
    await within(dialog).findByRole("button", { name: "Stop checking" });
    expect(within(dialog).getByRole("button", { name: "Add" })).toBeDisabled();
    const nav = within(dialog).getByRole("navigation", {
      name: "Settings",
    });
    await user.click(within(nav).getByRole("button", { name: "Connectors" }));
    await user.click(
      await within(dialog).findByRole("button", {
        name: "Stop checking",
      }),
    );
    expect(await within(dialog).findByRole("alert")).toHaveTextContent("Stopped checking");
    expect(within(dialog).queryByRole("button", { name: "Restart now" })).toBeNull();

    running = { ...running, instance: "new" };
    await user.click(within(dialog).getByRole("button", { name: "Check again" }));
    const callsTo = (path: string) => calls.filter((request) => new URL(request.url).pathname === path);
    await waitFor(() => expect(callsTo("/api/lifecycle/verify")).toHaveLength(1));
    expect(callsTo("/api/restart")).toHaveLength(1);
    expect(await within(dialog).findByText("Applied")).toBeVisible();
    expect(sessionStorage.getItem(ACTIVATION_STORAGE_KEY)).toBeNull();
  });

  it("heads a built-in module's settings with hz and its version", async () => {
    mockApi({
      ...answers,
      "/api/system/info": { version: "0.4.0", modules: [] },
    });
    renderAt("/doctor?settings=org");
    expect(
      await screen.findByRole("link", { name: "Open github.com/helmut-hoffer-von-ankershoffen/heinzel" }),
    ).toHaveAttribute("href", "https://github.com/helmut-hoffer-von-ankershoffen/heinzel");
    const dialog = screen.getByRole("dialog", { name: "Settings" });
    expect(within(dialog).getByText("First-party")).toHaveAttribute(
      "title",
      "https://github.com/helmut-hoffer-von-ankershoffen/heinzel",
    );
    expect(within(dialog).getByText("v0.4.0")).toBeInTheDocument();
  });

  it.each([
    [true, "Sign-in found by the connector’s local check."],
    [false, "No sign-in found."],
    [null, "Sign-in status unavailable."],
  ])("shows the connector’s local sign-in result (%s)", async (signedIn, expected) => {
    const { calls } = mockApi({
      ...answers,
      "/api/system/connector/list": {
        capabilities: [],
        connectors: [
          {
            name: "github",
            distribution: "heinzel-github",
            login: { signed_in: signedIn },
            checks: [],
            connect: [],
          },
          {
            name: "other",
            distribution: "heinzel-other",
            login: {
              signed_in: true,
              account: "other account",
            },
            checks: [],
            connect: [],
          },
        ],
      },
    });
    const user = userEvent.setup();
    renderAt("/doctor?settings=connectors");
    const dialog = await screen.findByRole("dialog", {
      name: "Settings",
    });
    const card = (await within(dialog).findByText("Connects: code-host, tracker")).closest("button") as HTMLElement;
    expect(calls.some((request) => new URL(request.url).pathname === "/api/system/connector/list")).toBe(false);
    await user.click(card);

    expect(await within(dialog).findByText(expected)).toBeVisible();
    expect(within(dialog).queryByText("other account")).toBeNull();
    expect(calls.some((request) => new URL(request.url).pathname === "/api/system/connector/test")).toBe(false);
  });

  it("shows the connector's own checks under Diagnostics in plain words, closed until opened", async () => {
    mockApi({
      ...answers,
      "/api/system/connector/list": {
        capabilities: [],
        connectors: [
          {
            name: "github",
            distribution: "heinzel-github",
            login: { signed_in: true },
            checks: [
              { name: "gh program", status: "up", detail: "", fix: "" },
              { name: "token scope", status: "degraded", detail: "No read:org scope.", fix: "Sign in again." },
            ],
          },
        ],
      },
    });
    const user = userEvent.setup();
    renderAt("/doctor?settings=connectors");
    const dialog = await screen.findByRole("dialog", { name: "Settings" });
    await user.click(
      (await within(dialog).findByText("Connects: code-host, tracker")).closest("button") as HTMLElement,
    );
    const summary = await within(dialog).findByText("Diagnostics");
    const details = summary.closest("details") as HTMLDetailsElement;
    expect(details.open).toBe(false);
    await user.click(summary);
    expect(within(details).getByText("gh program")).toBeVisible();
    expect(within(details).getByText("OK")).toBeVisible();
    expect(within(details).getByText("No read:org scope.")).toBeVisible();
    expect(within(details).getByText("What to do: Sign in again.")).toBeVisible();
    expect(within(details).getByText("Needs attention")).toBeVisible();
    expect(within(dialog).queryByText(/source review/i)).toBeNull();
  });

  it("counts every connector switched on for documents as in use, not only the default", async () => {
    const drive = plugin({ name: "drive", capabilities: ["drive:documents"], kinds: ["connector"] });
    const wiki = plugin({ name: "wiki", capabilities: ["wiki:documents"], kinds: ["connector"] });
    mockApi({
      ...answers,
      "/api/system/plugin/list": [drive, wiki],
      "/api/system/capability/list": {
        capabilities: [
          { name: "documents", summary: "Documents", modes: ["read"], bound: "drive", adapters: ["drive", "wiki"] },
        ],
        adapters: [],
        uses: [],
      },
    });
    renderAt("/doctor?settings=connectors");
    const dialog = await screen.findByRole("dialog", { name: "Settings" });
    const cards = await within(dialog).findAllByText("Connects: documents");
    expect(cards).toHaveLength(2);
    for (const card of cards) {
      expect(
        await within(card.closest("button") as HTMLElement).findByText("In use for documents"),
      ).toBeInTheDocument();
    }
  });

  it.each([
    { bound: "reader", modes: ["read"], writer: true, expected: /supports reading only/ },
    { bound: "reader", modes: ["read"], writer: false, expected: /supports reading only/ },
    { bound: "reader", modes: undefined, writer: false, expected: /is unknown/ },
    { bound: "reader", modes: [], writer: false, expected: /is unknown/ },
    { bound: "stale", modes: ["read"], writer: true, expected: /Calendar provider unavailable/ },
    { bound: null, modes: ["read"], writer: false, expected: /Calendar provider unavailable/ },
    { bound: "reader", modes: ["read", "write"], writer: false, expected: /Calendar provider: reader/ },
  ])(
    "uses reported calendar modes for $bound ($modes), alternative writer $writer",
    async ({ bound, modes, writer, expected }) => {
      const { calls } = mockApi({
        ...answers,
        "/api/system/plugin/list": [
          plugin({ name: "reader", kinds: ["connector"], capabilities: ["reader:calendar"] }),
        ],
        "/api/system/capability/list": {
          capabilities: [{ name: "calendar", summary: "Calendar", modes: ["read", "write"], bound }],
          adapters: [
            {
              adapter: "reader",
              capability: "calendar",
              modes,
              hosts: [],
              module: "reader",
              distribution: "heinzel-reader",
            },
            ...(writer
              ? [
                  {
                    adapter: "writer",
                    capability: "calendar",
                    modes: ["read", "write"],
                    hosts: [],
                    module: "writer",
                    distribution: "heinzel-writer",
                  },
                ]
              : []),
          ],
          uses: [],
        },
      });
      renderAt("/doctor?settings=connectors&calendarIntent=write");
      const region = await screen.findByRole("region", { name: "Calendar write permissions" });
      expect(await within(region).findByText(expected)).toBeVisible();
      if (modes?.includes("write") && bound === "reader") {
        expect(within(region).getByRole("button", { name: "Open Reader" })).toBeVisible();
        expect(within(region).getByText(/Signing in alone does not confirm write access/)).toBeVisible();
      } else {
        expect(within(region).queryByRole("button")).not.toBeInTheDocument();
        expect(within(region).queryByText(/Check your connector’s permissions/)).not.toBeInTheDocument();
        expect(
          within(region).getByText(
            writer
              ? /Installed providers with write support: writer/
              : /No installed calendar provider reports write support/,
          ),
        ).toBeVisible();
      }
      expect(calls.filter((request) => request.method === "POST")).toHaveLength(0);
    },
  );

  it.each([[], [github, clock]].map((plugins) => ({ plugins })))(
    "focuses calendar permission guidance without starting consent ($plugins.length plugins)",
    async ({ plugins }) => {
      const { calls } = mockApi({ ...answers, "/api/system/plugin/list": plugins });
      const user = userEvent.setup();
      renderAt("/doctor?settings=connectors&calendarIntent=write");
      const heading = await screen.findByRole("heading", { name: "Calendar write permissions" });
      await waitFor(() => expect(heading).toHaveFocus());
      expect(screen.getByText(/Calendar provider unavailable/)).toBeVisible();
      expect(screen.getByText(/Calendar changes are unavailable here/)).toBeVisible();
      expect(calls.filter((request) => request.method === "POST")).toHaveLength(0);
      await user.keyboard("{Escape}");
      expect(screen.queryByRole("dialog", { name: "Settings" })).not.toBeInTheDocument();
    },
  );

  it("leads from the chosen tracker straight to setup, with diagnostics still closed", async () => {
    let tracker: string | null = null;
    let connected = false;
    const call = {
      method: "POST",
      path: "/acme/connect",
      query: {},
      body: {},
      command: "hz acme connect",
      summary: "Connect this board.",
      read_only: false,
    };
    const setup = {
      id: "acme:setup",
      module: "acme",
      section: "acme",
      slot: "settings",
      bundle: "/setup.js",
      actions: { connect: { kind: "operation", operation: "connect", inputs: [], call } },
    };
    const other = { ...setup, id: "acme:check", bundle: "/check.js" };
    const { calls } = mockApi({
      ...answers,
      "/api/system/plugin/list": [plugin({ name: "acme", kinds: ["connector"], capabilities: ["board:tracker"] })],
      "/api/system/ui/views": [setup, other],
      "/api/system/config/show": () => ({
        ...report,
        settings: [
          {
            section: "suggest",
            key: "tracker",
            value: tracker,
            source: tracker ? "user" : "default",
            description: "Who gets your suggestions.",
            json_schema: {
              title: "Tracker",
              type: "string",
              "x-live": true,
              "x-options": { source: "values", values: ["board"], labels: { board: "Board" }, free: false },
            },
          },
        ],
      }),
      "/api/acme/connect": () => {
        connected = true;
        return { connected };
      },
      "/api/suggest/ready": () => {
        if (connected) return { ready: true, tracker: "Board", adapter: "board", project: "mine" };
        return tracker
          ? { ready: false, settings: "acme", tracker: "Board", reason: "Set up Board in Settings." }
          : { ready: false, settings: "suggest" };
      },
      "/api/system/config/set": () => {
        tracker = "board";
        return "config.toml";
      },
    });
    const { client, router } = renderAt("/?settings=suggest");
    client.setQueryData(["view-factory", setup.id, setup.bundle], () => ({ submit }: ViewProps) => (
      <button type="button" onClick={() => void submit("connect", {})}>
        Connect the board
      </button>
    ));
    client.setQueryData(["view-factory", other.id, other.bundle], () => () => <p>Check the board</p>);
    const settings = within(await screen.findByRole("dialog", { name: "Settings" }));
    await userEvent.selectOptions(await settings.findByRole("combobox", { name: "Tracker" }), "Board");
    const content = () => document.querySelector<HTMLElement>("[data-settings-content]") as HTMLElement;
    content().scrollTop = 850; // the choice was near the end of System
    await userEvent.click(await settings.findByRole("button", { name: "Set up Board" }));
    expect(router.state.location.search).toBe("?settings=acme");
    expect(await settings.findByText("Connect the board")).toBeVisible();
    expect(content().scrollTop).toBe(0);
    expect(settings.queryByText("Check the board")).toBeNull();
    await userEvent.click(settings.getByText("Diagnostics"));
    expect(await settings.findByText("Check the board")).toBeVisible();
    expect(settings.getAllByText("Connect the board")).toHaveLength(1);
    expect(calls.filter((call) => call.method === "POST").map((call) => new URL(call.url).pathname)).toEqual([
      "/api/system/config/set",
    ]);
    await userEvent.click(settings.getByRole("button", { name: "Connect the board" }));
    const confirm = await screen.findByRole("dialog", { name: "Connect this board." });
    expect(connected).toBe(false);
    await userEvent.click(within(confirm).getByRole("button", { name: "Run it" }));
    await waitFor(() => expect(client.getQueryData(keys.suggest.ready)).toMatchObject({ ready: true }));
    await userEvent.click(await screen.findByRole("button", { name: "Done" }));
    expect(calls.some((call) => call.url.includes("/suggest/send"))).toBe(false);
  });

  it("shows a connector in use that only one module's own setting names", async () => {
    const use = { kind: "operation", requirement: "tracker:write", capability: "tracker", modes: ["write"], hosts: [] };
    mockApi({
      ...answers,
      "/api/system/plugin/list": [
        plugin({ name: "issues", kinds: ["connector"], capabilities: ["issues:tracker"] }),
        plugin({ name: "work", kinds: ["connector"], capabilities: ["work:tracker"] }),
        plugin({ name: "idle", kinds: ["connector"], capabilities: ["idle:tracker"] }),
      ],
      "/api/system/capability/list": {
        capabilities: [{ name: "tracker", summary: "Issues.", modes: ["read", "write"], bound: "work" }],
        adapters: [],
        uses: [
          { ...use, requester: "suggest send", adapter: "issues", problem: null, setting: "suggest.tracker" },
          { ...use, requester: "acme read", adapter: "idle", problem: null, setting: null }, // the binding decides
        ],
      },
    });
    renderAt("/doctor?settings=connectors");
    const dialog = await screen.findByRole("dialog", { name: "Settings" });
    await waitFor(() => expect(within(dialog).getAllByText("In use for tracker")).toHaveLength(2));
    expect(within(dialog).getByText("Not in use yet").closest("button")).toHaveTextContent("Idle");
  });

  it("lists connectors as cards with what they connect, and opens one's settings inside Connectors", async () => {
    mockApi(answers);
    const user = userEvent.setup();
    renderAt("/doctor?settings=connectors");
    const dialog = await screen.findByRole("dialog", { name: "Settings" });
    const card = (await within(dialog).findByText("Connects: code-host, tracker")).closest("button") as HTMLElement;
    expect(card).toHaveTextContent("Connects: code-host, tracker");
    expect(await within(card).findByText("In use for tracker")).toBeInTheDocument();
    expect(
      within(dialog).getByRole("heading", {
        name: "Which connector serves what",
      }),
    ).toBeInTheDocument();
    await user.click(card);
    expect(await within(dialog).findByRole("heading", { name: "GitHub" })).toBeInTheDocument();
    expect(within(dialog).getByLabelText("API URL")).toHaveValue("https://api.github.com");
    const nav = within(dialog).getByRole("navigation", {
      name: "Settings",
    });
    expect(within(nav).getByRole("button", { name: "Connectors" })).toHaveAttribute("aria-current", "page");
  });

  it("finds a setting of any part by search", async () => {
    mockApi(answers);
    const user = userEvent.setup();
    renderAt("/doctor?settings=hz");
    const dialog = await screen.findByRole("dialog", { name: "Settings" });
    await user.type(await within(dialog).findByRole("searchbox"), "api_url");
    expect(await within(dialog).findByLabelText("API URL")).toBeInTheDocument();
  });

  it("puts Automatic updates on the Updates page, finds it by search and saves its switch", async () => {
    const { calls } = mockApi(answers);
    const user = userEvent.setup();
    renderAt("/doctor?settings=updates");
    const dialog = await screen.findByRole("dialog", { name: "Settings" });
    const toggle = await within(dialog).findByRole("switch", {
      name: "Automatic updates",
    });
    expect(toggle).toHaveAttribute("aria-checked", "true");
    expect(dialog).toHaveTextContent("after a 30-second warning you can postpone");
    await user.click(toggle);
    await waitFor(() => expect(lastSet(calls)).toBe("false")); // saved at once: no restart
    expect(within(dialog).queryByRole("button", { name: "Restart now" })).not.toBeInTheDocument();
    expect(calls.filter((call) => call.url.includes("/system/config/set")).at(-1)?.url).toContain("key=hz.auto_update");
    await user.click(within(dialog).getByRole("button", { name: "Configuration files" }));
    expect(within(dialog).queryByRole("switch", { name: "Automatic updates" })).not.toBeInTheDocument();
    await user.type(await within(dialog).findByRole("searchbox"), "automatic");
    expect(
      await within(dialog).findByRole("switch", {
        name: "Automatic updates",
      }),
    ).toBeInTheDocument();
  });

  it("disables Automatic updates and says why while hz runs from a source checkout", async () => {
    const { calls } = mockApi({
      ...answers,
      "/api/auto-update": {
        phase: "off",
        development: "Updates are managed by your source checkout.",
      },
    });
    const user = userEvent.setup();
    renderAt("/doctor?settings=updates");
    const dialog = await screen.findByRole("dialog", { name: "Settings" });
    const toggle = await within(dialog).findByRole("switch", {
      name: "Automatic updates",
    });
    await waitFor(() => expect(toggle).toBeDisabled());
    expect(toggle).toHaveAttribute("aria-checked", "false");
    expect(dialog).toHaveTextContent("Updates are managed by your source checkout.");
    await user.click(toggle);
    expect(calls.some((call) => call.url.includes("/system/config/set"))).toBe(false);
  });

  it("shows a configuration file in Finder through hz system config reveal", async () => {
    const { calls } = mockApi(answers);
    const user = userEvent.setup();
    renderAt("/doctor?settings=files");
    await user.click(await screen.findByRole("button", { name: "Show in Finder: user" }));
    await waitFor(() => expect(calls.some((call) => call.url.includes("/system/config/reveal"))).toBe(true));
    const reveal = calls.find((call) => call.url.includes("/system/config/reveal"));
    expect(reveal?.method).toBe("POST");
    expect(new URL(reveal?.url ?? "").searchParams.get("scope")).toBe("user");
  });

  it("offers no reveal button where hz can't open a file manager", async () => {
    mockApi({
      ...answers,
      "/api/system/config/show": {
        ...report,
        can_reveal: false,
        file_manager: "file manager",
      },
    });
    renderAt("/doctor?settings=files");
    await screen.findByRole("heading", { name: "Configuration files" });
    expect(
      screen.queryByRole("button", {
        name: /Show in Finder|Open folder/,
      }),
    ).not.toBeInTheDocument();
  });
});

describe("The time zones editor (a list of tables by its schema)", () => {
  it("shows each zone as a row, adds the browser's zone with 9–18, changes hours and removes a row", async () => {
    const { calls } = mockApi(answersWithRestart());
    const user = userEvent.setup();
    const { container } = renderAt("/doctor?settings=clock");
    const zones = await screen.findByRole("group", { name: "Zones" });
    expect(
      within(zones).getByRole("button", {
        name: /^Name \(Berlin\): Berlin · Europe\/Berlin/,
      }),
    ).toHaveClass("pr-3.5");
    // A plain name is a zone with the default hours.
    const from = within(zones).getByRole("combobox", {
      name: "Hours (New York) from",
    });
    expect(from).toHaveValue("9");
    expect(from.parentElement).toHaveClass("gap-3");
    await expectAccessible(container);

    await user.selectOptions(within(zones).getByRole("combobox", { name: "Hours (Berlin) to" }), "17");
    expect(calls.some((call) => call.url.includes("/system/config/set"))).toBe(false);
    await confirmSettingsApply(user);
    await waitFor(() =>
      expect(lastSet(calls)).toBe('[{ name = "Europe/Berlin", hours = [9, 17] }, { name = "America/New_York" }]'),
    );

    await user.click(within(zones).getByRole("button", { name: "Remove New York" }));
    expect(lastSet(calls)).toBe('[{ name = "Europe/Berlin", hours = [9, 17] }, { name = "America/New_York" }]');
    await confirmSettingsApply(user);
    await waitFor(() => expect(lastSet(calls)).toBe('[{ name = "Europe/Berlin", hours = [9, 18] }]'));

    await user.click(within(zones).getByRole("button", { name: "Add to Zones" }));
    const own = Intl.DateTimeFormat().resolvedOptions().timeZone;
    expect(lastSet(calls)).toBe('[{ name = "Europe/Berlin", hours = [9, 18] }]');
    await confirmSettingsApply(user);
    await waitFor(() => expect(lastSet(calls)).toContain(`{ name = "${own}", hours = [9, 18] }`));
  });

  it("never shows a deprecated setting, even one that is set, nor finds it by search", async () => {
    mockApi(answers);
    const user = userEvent.setup();
    renderAt("/doctor?settings=clock");
    await screen.findByRole("group", { name: "Zones" });
    expect(screen.queryByText("Working hours")).not.toBeInTheDocument();
    await user.type(screen.getByRole("searchbox"), "working_hours");
    expect(await screen.findByText("No setting matches.")).toBeInTheDocument();
  });

  it("marks the first zone as yours, reorders rows, and puts your own zone on top", async () => {
    const { calls } = mockApi(answersWithRestart());
    const user = userEvent.setup();
    renderAt("/doctor?settings=clock");
    const zones = await screen.findByRole("group", { name: "Zones" });
    const [berlin, newYork] = within(zones).getAllByRole("listitem");
    expect(within(berlin as HTMLElement).getByText("Primary")).toBeInTheDocument();
    expect(within(newYork as HTMLElement).queryByText("Primary")).not.toBeInTheDocument();
    expect(within(zones).getByRole("button", { name: "Move Berlin up" })).toBeDisabled();
    expect(within(zones).getByRole("button", { name: "Move New York down" })).toBeDisabled();
    await user.click(within(zones).getByRole("button", { name: "Move New York up" }));
    expect(calls.some((call) => call.url.includes("/system/config/set"))).toBe(false);
    await confirmSettingsApply(user);
    await waitFor(() =>
      expect(lastSet(calls)).toBe('[{ name = "America/New_York" }, { name = "Europe/Berlin", hours = [9, 18] }]'),
    );
  });

  it("offers your own time zone when it isn't in the list, at the top", async () => {
    const own = Intl.DateTimeFormat().resolvedOptions().timeZone;
    const other = own === "Asia/Kolkata" ? "Asia/Tokyo" : "Asia/Kolkata";
    const zones = report.settings.map((setting) =>
      setting.key === "zones" ? { ...setting, value: [{ name: other, hours: [9, 18] }] } : setting,
    );
    const { calls } = mockApi({
      ...answersWithRestart(),
      "/api/system/config/show": { ...report, settings: zones },
    });
    const user = userEvent.setup();
    renderAt("/doctor?settings=clock");
    await user.click(await screen.findByRole("button", { name: /^Use my time zone/ }));
    expect(calls.some((call) => call.url.includes("/system/config/set"))).toBe(false);
    await confirmSettingsApply(user);
    await waitFor(() =>
      expect(lastSet(calls)).toBe(`[{ name = "${own}", hours = [9, 18] }, { name = "${other}", hours = [9, 18] }]`),
    );
  });

  it("picks a time zone by searching", async () => {
    const { calls } = mockApi(answersWithRestart());
    const user = userEvent.setup();
    renderAt("/doctor?settings=clock");
    const zones = await screen.findByRole("group", { name: "Zones" });
    await user.click(within(zones).getByRole("button", { name: /^Name \(Berlin\)/ }));
    await user.type(screen.getByRole("combobox", { name: "Search time zones" }), "tokyo");
    await user.click(screen.getByRole("option", { name: /Tokyo/ }));
    expect(calls.some((call) => call.url.includes("/system/config/set"))).toBe(false);
    await confirmSettingsApply(user);
    await waitFor(() => expect(lastSet(calls)).toContain('name = "Asia/Tokyo", hours = [9, 18]'));
  });

  it("shows the server's error when a change is refused", async () => {
    const { calls } = mockApi({
      ...answersWithRestart(),
      "/api/system/config/set-many": {
        status: 400,
        body: {
          error: "Invalid value for clock.zones: end before start",
        },
      },
    });
    const user = userEvent.setup();
    renderAt("/doctor?settings=clock");
    const zones = await screen.findByRole("group", { name: "Zones" });
    await user.selectOptions(within(zones).getByRole("combobox", { name: "Hours (Berlin) to" }), "3");
    expect(await screen.findByRole("button", { name: "Restart now" })).toBeInTheDocument();
    expect(calls.some((call) => call.url.includes("/system/config/set"))).toBe(false);
    await confirmSettingsApply(user);
    await waitFor(() =>
      expect(screen.getAllByRole("alert").some((alert) => alert.textContent?.includes("end before start"))).toBe(true),
    );
  });

  it("saves a confirmed change for the next launch when the server cannot restart itself", async () => {
    const { calls } = mockApi(answersWithRestart(false));
    const user = userEvent.setup();
    renderAt("/doctor?settings=clock");
    const zones = await screen.findByRole("group", { name: "Zones" });
    await user.selectOptions(within(zones).getByRole("combobox", { name: "Hours (Berlin) to" }), "17");
    expect(calls.some((call) => call.url.includes("/system/config/set"))).toBe(false);

    await confirmSettingsApply(user);

    await waitFor(() => expect(calls.some((call) => call.url.includes("/system/config/set"))).toBe(true));
    expect(await screen.findByText("Saved. It applies the next time Heinzel starts.")).toHaveAttribute(
      "role",
      "status",
    );
    expect(lastSet(calls)).toBe('[{ name = "Europe/Berlin", hours = [9, 17] }, { name = "America/New_York" }]');
    expect(calls.some((call) => call.url.endsWith("/api/restart"))).toBe(false);
  });
});

describe("Installed plugins by kind", () => {
  const acme = plugin({
    name: "acme",
    summary: "Acme, a made-up company.",
    themes: ["acme"],
    playbooks: ["engineering-team"],
    kinds: ["theme", "playbook"],
  });

  it("badges what each plugin brings, says what exactly, and filters by kind", async () => {
    mockApi({
      ...answers,
      "/api/system/plugin/list": [github, clock, acme],
      "/api/system/plugin/search": { plugins: [], warnings: [] },
    });
    const user = userEvent.setup();
    const { container } = renderAt("/doctor?settings=plugins");
    const row = (await screen.findByText("GitHub", { selector: "span *, span" })).closest("li") as HTMLElement;
    expect(within(row).getByTitle("Connector: code-host, tracker")).toBeInTheDocument();
    const acmeRow = screen.getByText("ACME", { selector: "li span" }).closest("li") as HTMLElement;
    expect(within(acmeRow).getByTitle("Theme: acme")).toBeInTheDocument();
    expect(within(acmeRow).getByTitle("Playbook: engineering-team")).toBeInTheDocument();
    await expectAccessible(container);
    // An exclusive filter is a radiogroup (design/README.md, Choices).
    await user.click(screen.getByRole("radio", { name: "Theme", checked: false }));
    expect(screen.getByRole("radio", { name: "Theme" })).toHaveAttribute("aria-checked", "true");
    expect(screen.queryByTitle("Connector: code-host, tracker")).not.toBeInTheDocument();
    expect(screen.getByTitle("Theme: acme")).toBeInTheDocument();
  });
});

describe("Where settings live", () => {
  it("keeps the capitals of acronyms in module and setting names", () => {
    expect(displayName("ai")).toBe("AI");
    expect(displayName("clock", "World clock: what time it is.")).toBe("Clock");
    expect(displayName("mcp")).toBe("MCP");
    expect(displayName("cli")).toBe("CLI");
    expect(displayName("github")).toBe("GitHub");
    expect(displayName("heinzel-imap", "Mailboxes with IMAP.")).toBe("Mailbox");
    expect(displayName("ai-access")).toBe("AI Access");
    expect(inWords("ui_port")).toBe("UI port");
    expect(inWords("api_allowed_hosts")).toBe("API allowed hosts");
    expect(inWords("weekly_digest")).toBe("Weekly digest");
  });

  it("names plugins as their authors write them", () => {
    expect(displayName("github", github.summary)).toBe("GitHub");
    expect(displayName("atlassian", "Read Jira issues")).toBe("Atlassian");
    expect(displayName("google", "Read Google Docs")).toBe("Google");
  });

  it("puts layer plugins under Organisation, alphabetically with You and Team, and keeps connectors", () => {
    const layerPlugin = (name: string, layer: object, extra: Partial<SchemaPluginInfo> = {}) =>
      plugin({
        name,
        layers: [
          {
            module: name,
            parent: null,
            site: null,
            label: "company",
            ...layer,
          },
        ],
        ...extra,
      });
    const acme = layerPlugin("acme", {}, { capabilities: ["acme:tracker"], kinds: ["connector"] });
    const checkout = layerPlugin("acme-payments-checkout", {
      parent: "acme-payments",
      site: "acme-lisbon",
      label: "team",
    });
    const payments = layerPlugin("acme-payments", {
      parent: "acme",
      label: "org",
    });
    const lisbon = layerPlugin("acme-lisbon", {
      parent: "acme",
      label: "site",
    });
    const TITLES: Record<string, string> = {
      acme: "ACME",
      "acme-lisbon": "ACME Lisbon",
      "acme-payments": "ACME Payments",
      "acme-payments-checkout": "ACME Payments Checkout",
    };
    const entry = (name: string) => ({
      id: `${name}:@settings`,
      module: name,
      plugin: `heinzel-${name}`,
      title: TITLES[name] ?? name,
      icon: "code" as const,
      declared: false,
      order: 1000,
      settings: { group: "organisation" as const, sections: [name] },
    });
    const names = ["acme-lisbon", "acme-payments-checkout", "acme", "acme-payments"];
    const nav = settingsNav(names, [github, acme, checkout, payments, lisbon], names.map(entry));
    const organisation = nav.pages.filter((page) => page.heading === "organisation").map((page) => page.title);
    expect(organisation).toEqual(["ACME", "ACME Lisbon", "ACME Payments", "ACME Payments Checkout", "Team", "You"]);
    const status = (id: string) => nav.pages.find((page) => page.id === `${id}:@settings`)?.status;
    expect(status("acme-lisbon")).toBe("Site layer of ACME");
    expect(status("acme")).toBe("Company layer");
    expect(status("acme-payments-checkout")).toBe("Team layer of ACME Payments, at ACME Lisbon");
    expect(nav.connectors.map((connector) => connector.id)).toContain("acme");
    // A plugin that is no layer keeps Preferences.
    const other = settingsNav(
      ["weather"],
      [plugin({ name: "weather" })],
      [
        {
          ...entry("weather"),
          settings: { group: "preferences", sections: ["weather"] },
        },
      ],
    );
    expect(other.pages.find((page) => page.id === "weather:@settings")?.heading).toBe("preferences");
  });

  it("writes ACME in capitals and drops the heinzel- prefix; no plugin name starts in lowercase", () => {
    expect(displayName("acme-lisbon", "Acme Lisbon, a made-up site.")).toBe("ACME Lisbon");
    expect(displayName("heinzel-slack", "ask in their own Slack DM")).toBe("Slack");
    expect(displayName("example", "Show how a plugin is built.")).toBe("Example");
    for (const name of ["acme-lisbon", "slack", "example", "heinzel-acme", "clock", "weather", "tailscale", "zoom"])
      expect(displayName(name)).toMatch(/^[A-Z]/);
  });

  it("lists every sidebar group alphabetically by display name, core and plugin pages together", () => {
    const entry = (name: string, title: string) => ({
      id: `${name}:@settings`,
      module: name,
      plugin: `heinzel-${name}`,
      title,
      icon: "code" as const,
      declared: true,
      order: 1000,
      settings: { group: "preferences" as const, sections: [name] },
    });
    const nav = settingsNav(
      [],
      [],
      [
        entry("slack", "Slack"),
        entry("acme-lisbon", "ACME Lisbon"),
        entry("example", "Example"),
        entry("w", "World clock"),
      ],
    );
    for (const heading of ["preferences", "customize", "organisation", "computer"]) {
      const labels = nav.pages.filter((page) => page.heading === heading).map((page) => page.title);
      expect(labels).toEqual(
        [...labels].sort(new Intl.Collator(undefined, { sensitivity: "base", numeric: true }).compare),
      );
    }
    expect(nav.pages.filter((page) => page.heading === "preferences").map((page) => page.title)).toEqual([
      "ACME Lisbon",
      "Appearance",
      "Browser",
      "Example",
      "Notifications",
      "Slack",
      "World clock",
    ]);
  });

  it("gives a plugin page without its own icon the plugin glyph, not code brackets", () => {
    const nav = settingsNav(
      ["slack"],
      [],
      [
        {
          id: "slack:@settings",
          module: "slack",
          plugin: "heinzel-slack",
          title: "Slack",
          icon: "code",
          declared: false,
          order: 1000,
          settings: { group: "preferences", sections: ["slack"] },
        },
      ],
    );
    expect(nav.pages.find((page) => page.id === "slack:@settings")?.icon).toBe(
      PAGES.find((p) => p.id === "plugins")?.icon,
    );
  });

  it("puts every module with settings under Preferences, General first, and connectors apart", () => {
    const nav = settingsNav(
      ["hz", "org", "github", "clock", "capabilities", "acme"],
      [github, clock],
      [
        clockNav,
        {
          id: "acme:@settings",
          module: "acme",
          plugin: "heinzel-acme",
          title: "Acme",
          icon: "code",
          declared: false,
          order: 1000,
          settings: { group: "preferences", sections: ["acme"] },
        },
      ],
    );
    const ids = nav.pages.map((entry) => entry.id);
    expect(ids.filter((id) => ["appearance", "notifications"].includes(id))).toEqual(["appearance", "notifications"]);
    expect(ids).toContain("acme:@settings");
    expect(ids).not.toContain("github");
    expect(nav.pages.find((entry) => entry.id === "clock:main")?.plugin).toBe(clock);
    // Each setting section has exactly one page.
    for (const [section, page] of [
      ["system.runner.chat", "ai"],
      ["ai.access", "ai"],
      ["heinzel.dreaming", "heinzels"],
      ["system.sound", "appearance"],
      ["system.notify", "notifications"],
      ["org", "you"],
      ["system.daemon", "daemon"],
      ["system.directory", "system"],
      ["suggest", "system"],
    ] as const)
      expect(pageOf(section, nav.pages)?.id).toBe(page);
    expect(nav.connectors.map((entry) => entry.title)).toEqual(["GitHub"]);
  });

  it("writes values as TOML `hz system config set` reads", () => {
    expect(toToml([{ name: "Asia/Tokyo", hours: [10, 19] }])).toBe('[{ name = "Asia/Tokyo", hours = [10, 19] }]');
    expect(toToml(["a", 'b"c'])).toBe('["a", "b\\"c"]');
    expect(toToml({ "odd key": true })).toBe('{ "odd key" = true }');
    expect(toToml([1, null, Number.NaN, Number.NEGATIVE_INFINITY])).toBe("[1, nan, -inf]");
    expect(toToml("a\x7fb")).toBe('"a\\u007fb"');
  });
});

describe("Settings: one place for everything", () => {
  const list = [
    {
      id: "clock:primary-zone",
      module: "clock",
      kind: "status",
      title: "Your time zone",
      slots: { footer: true, sidebar: false },
      defaults: { footer: true, sidebar: false },
    },
  ];
  const entry = {
    module: "clock",
    plugin: "heinzel-clock",
    order: 900,
    refresh: 60,
    problem: null,
  };
  const ui = {
    ...answers,
    "/api/system/ui/list": list,
    "/api/system/ui/show": list,
    "/api/system/ui/hide": list,
    "/api/system/ui/status": [
      {
        ...entry,
        id: "clock:primary-zone",
        slots: { footer: true, sidebar: false },
        item: {
          text: "Berlin",
          tone: "neutral",
          icon: "globe",
          live: { kind: "clock", zone: "Europe/Berlin" },
        },
      },
    ],
  };

  it("keeps AI access under AI alone, and appearance under Appearance", async () => {
    mockApi(ui);
    const ai = renderAt("/doctor?settings=ai");
    expect(await screen.findByText("AI access")).toBeInTheDocument();
    ai.unmount();
    renderAt("/doctor?settings=appearance");
    expect(await screen.findByRole("radiogroup", { name: "Mode" })).toBeInTheDocument();
    expect(screen.queryByText("AI access")).not.toBeInTheDocument();
  });

  it("shows each placement of World clock in plain words with a live preview and a switch", async () => {
    const { calls } = mockApi(ui);
    const user = userEvent.setup();
    const { container } = renderAt("/doctor?settings=clock");
    const dialog = await screen.findByRole("dialog", { name: "Settings" });
    expect(await within(dialog).findByText("In the footer")).toBeInTheDocument();
    expect(within(dialog).getByText("In the sidebar")).toBeInTheDocument();
    const footer = container.querySelector('[data-preview="footer"]') as HTMLElement;
    await waitFor(() => expect(footer).toHaveTextContent(/Berlin \d{2}:\d{2}:\d{2}/));
    expect(container.querySelector('[data-preview="sidebar"]')).toHaveClass("opacity-40");
    await expectAccessible(container);
    await user.click(
      within(dialog).getByRole("switch", {
        name: "Show in sidebar: Your time zone",
      }),
    );
    await waitFor(() => expect(calls.some((call) => call.url.includes("/system/ui/show"))).toBe(true));
  });

  it("finds a page by what is on it, and every setting by its name", async () => {
    mockApi(ui);
    const user = userEvent.setup();
    renderAt("/doctor?settings=");
    const dialog = await screen.findByRole("dialog", { name: "Settings" });
    await user.type(await within(dialog).findByRole("searchbox"), "volume");
    const pages = await within(dialog).findByRole("region", {
      name: "Settings pages",
    });
    await user.click(within(pages).getByRole("button", { name: "Appearance" }));
    expect(await within(dialog).findByRole("radiogroup", { name: "Mode" })).toBeInTheDocument();
  });

  it("opens old links where their setting moved", async () => {
    mockApi(ui);
    renderAt("/doctor?settings=org");
    const nav = await screen.findByRole("navigation", { name: "Settings" });
    expect(await within(nav).findByRole("button", { name: "You" })).toHaveAttribute("aria-current", "page");
  });
});
