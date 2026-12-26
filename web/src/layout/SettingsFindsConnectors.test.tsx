import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import type { SchemaConfigReport, SchemaPluginInfo } from "@/api/client";
import { config, shell } from "@/test/fixtures";
import { expectAccessible, mockApi } from "@/test/render";
import { renderAt } from "@/test/renderApp";

const brave = {
  name: "brave",
  distribution: "heinzel-brave",
  version: "0.1.0",
  modules: ["brave"],
  summary: "Brave Search for your Heinzels.",
  source_kind: "git",
  first_party: true,
  enabled: true,
  error: null,
  layers: [],
  capabilities: ["brave:web-search"],
  playbooks: [],
  themes: [],
  kinds: ["connector"],
} as unknown as SchemaPluginInfo;

const report: SchemaConfigReport = {
  ...config,
  settings: [
    ...config.settings,
    {
      section: "brave",
      key: "api_key_name",
      value: "heinzel/larch-secret",
      default: "heinzel/brave",
      source: "user",
      env: "HZ_BRAVE__API_KEY_NAME",
      description: "Where the key is kept.",
      json_schema: { type: "string", title: "Key name" },
    },
    {
      section: "brave",
      key: "results",
      value: 5,
      default: 5,
      source: "default",
      env: "HZ_BRAVE__RESULTS",
      description: "How many results Brave returns.",
      json_schema: { type: "integer", title: "Results" },
    },
  ],
};

const server = {
  id: "user:birch",
  name: "birch",
  host: "mcp.example.org",
  command: null,
  arguments: 0,
  env_keys: ["LARCH_TOKEN"],
  header_keys: [],
  status: "ready",
  enabled: true,
  scope: "user",
  source: "code-user",
  origin: null,
  transport: "http",
  auth: "env",
};

function open() {
  mockApi({
    ...shell,
    "/api/system/config/show": report,
    "/api/system/plugin/list": [brave],
    "/api/system/claude/list": { servers: [server], skills: [], skipped: [], connectors: 0, notice: null },
  });
  return renderAt("/?settings=appearance");
}

async function search(query: string) {
  const rendered = open();
  await userEvent.type(await screen.findByRole("searchbox", { name: /settings/i }), query);
  return rendered;
}

const connectors = () => screen.findByRole("region", { name: "Connectors" });

describe("the search of Settings finds connectors", () => {
  it.each([
    ["its name", "brave"],
    ["what it connects", "web search"],
    ["the name of its key", "api key"],
    ["the variable of its key", "BRAVE__API_KEY"],
  ])("by %s, and opens it under Connectors", async (_, query) => {
    await search(query);
    const hit = within(await connectors()).getByRole("button", { name: /^Brave/ });
    await userEvent.click(hit);
    expect(await screen.findByText("Connects: web-search", { exact: false })).toBeVisible();
    expect(screen.queryByRole("region", { name: "Connectors" })).toBeNull();
  });

  it("finds an MCP server by its name or the name of its key, and opens where it is switched", async () => {
    const { container } = await search("larch token");
    const hit = within(await connectors()).getByRole("button", { name: /^birch/ });
    expect(screen.queryByText("No setting matches.")).toBeNull();
    await expectAccessible(container);
    await userEvent.click(hit);
    expect(await screen.findByRole("heading", { name: "MCP servers" })).toBeVisible();
  });

  it("stands above the matching settings", async () => {
    await search("brave");
    const found = await connectors();
    const setting = screen.getByText("How many results Brave returns.");
    expect(found.compareDocumentPosition(setting) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it.each(["larch secret", "zebra"])("says nothing matches for %s: values are not searched", async (query) => {
    await search(query);
    expect(await screen.findByText("No setting matches.")).toBeVisible();
    expect(screen.queryByRole("region", { name: "Connectors" })).toBeNull();
  });
});
