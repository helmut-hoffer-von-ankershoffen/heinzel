// "Where do I put my Brave key?": the search of Settings shows the connector itself, by whatever word a person has for
// it, above the settings that mention it.
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it } from "vitest";
import type { SchemaAccessOption, SchemaConnector, SchemaPluginInfo, SchemaSettingInfo } from "@/api/client";
import { config, shell } from "@/test/fixtures";
import { expectAccessible, mockApi } from "@/test/render";
import { renderAt } from "@/test/renderApp";

const plugin = (name: string, summary: string, capability: string): SchemaPluginInfo =>
  ({
    name,
    distribution: `heinzel-${name}`,
    version: "0.1.0",
    modules: [name],
    summary,
    source_kind: "index",
    first_party: true,
    enabled: true,
    error: null,
    layers: [],
    capabilities: [`${name}:${capability}`],
    playbooks: [],
    themes: [],
    kinds: ["connector"],
  }) as unknown as SchemaPluginInfo;
const brave = plugin("brave", "Brave Search for your Heinzels.", "web-search");
const larch = plugin("larch", "Letters of Larch.", "mail");

const provider = (name: string, more: Partial<SchemaConnector>): SchemaConnector =>
  ({
    name,
    title: name,
    distribution: `heinzel-${name}`,
    builtin: false,
    state: "connected",
    login: null,
    capabilities: [],
    tools: [],
    checks: [],
    connect: [],
    bind: [],
    testable: false,
    sign_in: false,
    ...more,
  }) as unknown as SchemaConnector;

const birch = {
  name: "birch",
  title: "Birch AI",
  summary: "Models of Birch.",
  status: "needs setup",
  in_use: false,
  setup: "plugin-model",
  key: "missing",
  goes_to: "Birch",
  models: [],
} as unknown as SchemaAccessOption;

const place = (name: string, about: string, state: string) => ({
  place: `place-${name}`,
  name,
  about,
  state,
  account: "",
  by_itself: "no",
  last_fault: null,
  last_used: null,
  letter: name.charAt(0),
  off_here: false,
  signing_in: null,
  since: null,
  source: "claude",
  tools: 3,
  why: "",
  yes_as: null,
});

const setting = {
  section: "heinzel",
  section_title: "Contracts",
  key: "searches_month_max",
  value: 1000,
  default: 1000,
  source: "default",
  env: "HZ_HEINZEL__SEARCHES_MONTH_MAX",
  description: "How often your Heinzels may ask your search service, such as Brave Search.",
  json_schema: { type: "integer", title: "Most web searches a month", default: 1000 },
} as unknown as SchemaSettingInfo;

const switchOf = {
  ...setting,
  key: "searches_ask_first",
  value: false,
  default: false,
  description: "The words of a search go to your search service.",
  json_schema: { type: "boolean", title: "Ask me before a search", default: false },
} as unknown as SchemaSettingInfo;

const dreaming = {
  ...switchOf,
  key: "dreaming",
  section_title: "Contracts",
  value: true,
  default: true,
  env: "HZ_HEINZEL__DREAMING",
  description: "Once a night each Heinzel you talked with thinks back on its day.",
  json_schema: { type: "boolean", title: "Dreaming at night", default: true },
} as unknown as SchemaSettingInfo;

type Mac = {
  plugins?: SchemaPluginInfo[] | (() => Promise<never>);
  catalogue?: string[];
  standing?: Record<string, unknown>;
};
function open(path: string, { plugins = [brave, larch], catalogue = [], standing = {} }: Mac = {}) {
  sessionStorage.setItem("hz.token", "test-token");
  mockApi({
    ...shell,
    "/api/system/config/show": { ...config, settings: [...config.settings, setting, switchOf, dreaming] },
    "/api/system/plugin/list": plugins,
    "/api/system/plugin/search": {
      plugins: catalogue.map((name) => ({
        name: `heinzel-${name}`,
        short_name: name,
        description: "Your Heinzels search the web.",
        install_spec: `heinzel-${name}`,
        installed: false,
        community: false,
      })),
      warnings: [],
    },
    "/api/system/connector/list": {
      connectors: [
        provider("brave", {}),
        provider("larch", { state: "not-signed-in", sign_in: true, login: { signed_in: false } as never }),
      ],
      capabilities: [],
    },
    "/api/ai/access/list": { options: [birch], note: null },
    "/api/heinzel/tool-places": {
      here: true,
      machine: "larch",
      hidden: [],
      places: [
        place("Helmi Notes", "Search and write notes.", "signed-in"),
        place("Nele Post", "Read and draft e-mail.", "sign-in"),
        { ...place("Slack", "Reads and writes in your channels.", "in-claude"), source: "account" },
        { ...place("Gmail", "Reads and writes your mail at Google.", "signed-in"), source: "account" },
        place("Uber", "Shows rides and what they cost.", "not-possible"),
      ],
    },
    "/api/heinzel/web-search-standing": {
      service: "Brave Search",
      key: "missing",
      key_page: "https://keys.fixture.net/",
      says: "Brave Search has no key yet.",
      used: 0,
      month_max: 1000,
      left: 1000,
      usd_each: 0.005,
      ...standing,
    },
  });
  return renderAt(path);
}
const dialog = () => screen.findByRole("dialog", { name: "Settings" });
type User = ReturnType<typeof userEvent.setup>;
const look = async (user: User, words: string) => {
  const box = within(await dialog());
  const field = await box.findByLabelText("Filter settings");
  await user.clear(field);
  await user.type(field, words);
  return box;
};
/** The row of a connector for these words. */
const row = async (user: User, words: string, name: RegExp) =>
  within(await (await look(user, words)).findByRole("region", { name: "Connectors" })).findByRole("button", { name });

it("shows the connector first and the settings that mention it below, and opens it with the cursor in the key", async () => {
  const user = userEvent.setup();
  open("/?settings=");
  const found = await row(user, "brave", /^Brave Search Needs a key$/);
  const box = within(await dialog());
  const about = box.getByText("Most web searches a month");
  expect(found.compareDocumentPosition(about) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  expect(box.queryByText("Contracts")).toBeNull();
  expect(box.getByRole("region", { name: "Web search" })).toContainElement(about);
  await expectAccessible(await dialog());
  await user.click(found);
  await waitFor(() => expect(screen.getByLabelText("Key for Brave Search")).toHaveFocus());
  // Its own page has the number a month too.
  expect(screen.getByText("Most web searches a month")).toBeInTheDocument();
});

it("finds it by every word for what it does and for its key", async () => {
  const user = userEvent.setup();
  open("/?settings=", { standing: { key: "kept", left: 996 } });
  for (const words of ["search", "web search", "Suche", "key", "API key", "Schlüssel", "brave key"])
    expect(await row(user, words, /^Brave Search Ready, 996 searches left this month$/), words).toBeInTheDocument();
});

it("finds every other connector by name, by what it is about and by its sign-in, plugin or MCP server", async () => {
  const user = userEvent.setup();
  open("/?settings=");
  for (const words of ["larch", "mail", "sign in", "anmelden"])
    expect(await row(user, words, /^Larch Sign in$/), words).toBeInTheDocument();
  for (const words of ["nele", "e-mail", "Post", "Anmeldung"])
    expect(await row(user, words, /^Nele Post Sign in$/), words).toBeInTheDocument();
  await user.click(await row(user, "helmi", /^Helmi Notes Ready$/));
  const box = within(await dialog());
  expect(await box.findByText("Helmi Notes")).toBeInTheDocument();
  expect(box.queryByText("Nele Post")).toBeNull();
});

it("finds what the Claude account has, and what needs another way", async () => {
  const user = userEvent.setup();
  open("/?settings=");
  expect(await row(user, "slack", /^Slack Connect in Claude$/)).toBeInTheDocument();
  expect(await row(user, "uber", /^Uber Needs another way$/)).toBeInTheDocument();
  await user.click(await row(user, "gmail", /^Gmail Ready$/));
  expect(await within(await dialog()).findByText("Gmail")).toBeInTheDocument();
});

it("finds an AI by its key, and opens its set-up with the cursor in the field", async () => {
  const user = userEvent.setup();
  open("/?settings=");
  for (const words of ["key", "Schlüssel"])
    expect(await row(user, words, /^Birch AI Needs a key$/), words).toBeInTheDocument();
  await user.click(await row(user, "birch", /^Birch AI/));
  const setUp = within(await screen.findByRole("dialog", { name: /Birch AI/ }));
  await waitFor(() => expect(setUp.getByLabelText("API key")).toHaveFocus());
});

it("offers the plugin on a Mac without it, and leads to where it is added", async () => {
  const user = userEvent.setup();
  open("/?settings=", { plugins: [larch], catalogue: ["brave"] });
  const box = await look(user, "brave");
  expect(await box.findByText("Brave Search is a plugin.")).toBeInTheDocument();
  await user.click(await box.findByRole("button", { name: "Add it" }));
  expect(await box.findByText("Your Heinzels search the web.")).toBeInTheDocument();
  expect(await box.findByRole("button", { name: "Install" })).toBeInTheDocument();
});

it("says so while no catalogue has the plugin, and offers nothing for the word key alone", async () => {
  const user = userEvent.setup();
  open("/?settings=", { plugins: [larch] });
  const box = await look(user, "brave");
  expect(await box.findByText("Brave Search is a plugin. It can't be added yet.")).toBeInTheDocument();
  expect(box.queryByRole("button", { name: "Add it" })).toBeNull();
  await look(user, "key");
  expect(box.queryByText(/is a plugin/)).toBeNull();
});

it("leads to the key by one link, whichever plugin searches", async () => {
  open("/?settings=web-search");
  await waitFor(() => expect(screen.getByLabelText("Key for Brave Search")).toHaveFocus());
});

it("leads to the offer by that link on a Mac without one", async () => {
  open("/?settings=web-search", { plugins: [larch], catalogue: ["brave"] });
  expect(await screen.findByRole("button", { name: "Add it" })).toBeInTheDocument();
});

it("says that it still looks, instead of that there is nothing, while the plugins are read", async () => {
  const user = userEvent.setup();
  open("/?settings=", { plugins: () => new Promise<never>(() => {}) });
  const box = await look(user, "zebra");
  expect(await box.findByText("Looking for installed connectors…")).toBeInTheDocument();
  expect(box.queryByText("No setting matches.")).toBeNull();
});

it("has the switch for the search beside the connectors, with a search service and without one", async () => {
  open("/?settings=connectors", { plugins: [larch] });
  const part = within(await dialog());
  expect(await part.findByRole("switch", { name: /Ask me before a search/ })).not.toBeChecked();
});

it("has one plain switch for the nights of all Heinzels, on their own page and not among the contracts", async () => {
  const { container } = open("/doctor?settings=heinzels");
  const nav = await screen.findByRole("navigation", { name: "Settings" });
  expect(await within(nav).findByRole("button", { name: "Heinzels" })).toHaveAttribute("aria-current", "page");
  const night = await screen.findByRole("region", { name: "At night" });
  expect(within(night).getByRole("switch", { name: /Dreaming at night/ })).toBeChecked();
  expect(within(await dialog()).queryByText("Contracts")).not.toBeInTheDocument();
  await expectAccessible(container);
});
