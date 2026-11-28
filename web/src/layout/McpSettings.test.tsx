import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it } from "vitest";
import { config, shell } from "@/test/fixtures";
import { expectAccessible, mockApi } from "@/test/render";
import { renderAt } from "@/test/renderApp";

const token = {
  id: "ab12cd34",
  actor: "claude-code",
  scope: "write",
  created: "2026-11-14T10:00:00Z",
  expires: "2027-02-12T10:00:00Z",
  last_used: null,
};

it("shows one MCP switch even when the configuration schema includes it", async () => {
  mockApi({
    ...shell,
    "/api/system/config/show": {
      ...config,
      settings: [
        ...config.settings,
        {
          section: "hz",
          key: "mcp_http",
          value: false,
          default: false,
          source: "default",
          env: "HZ_MCP_HTTP",
          description: "Serve MCP to other agents.",
          json_schema: { type: "boolean", title: "MCP for other agents" },
        },
      ],
    },
    "/api/_web/mcp": { enabled: false, tokens: [] },
  });
  const user = userEvent.setup();
  renderAt("/doctor?settings=mcp");
  const dialog = await screen.findByRole("dialog", { name: "Settings" });
  expect(await within(dialog).findAllByRole("switch")).toHaveLength(1);
  expect(within(dialog).getByRole("switch", { name: "Serve MCP to other agents" })).toBeInTheDocument();
  await user.type(within(dialog).getByRole("searchbox"), "mcp");
  expect(within(dialog).queryByRole("switch")).not.toBeInTheDocument();
  await user.click(within(dialog).getAllByRole("button", { name: "MCP" })[1] as HTMLElement);
  expect(await within(dialog).findAllByRole("switch")).toHaveLength(1);
});

it("switches MCP on, makes a token shown once with copy buttons, and revokes it", async () => {
  let state = { enabled: false, tokens: [] as (typeof token)[] };
  const { calls } = mockApi({
    ...shell,
    "/api/_web/mcp": async (request: Request) => {
      if (request.method === "PUT")
        state = { ...state, enabled: ((await request.json()) as { enabled: boolean }).enabled };
      return state;
    },
    "/api/_web/mcp/tokens": () => {
      state = { ...state, tokens: [token] };
      return { ...token, token: "hzmcp_secret-shown-once" };
    },
    "/api/_web/mcp/tokens/ab12cd34": () => {
      state = { ...state, tokens: [] };
      return { revoked: [token] };
    },
  });
  const user = userEvent.setup();
  const { container } = renderAt("/doctor?settings=mcp");
  const dialog = await screen.findByRole("dialog", { name: "Settings" });
  expect(await within(dialog).findByText("MCP is off. Nothing answers at /mcp.")).toBeInTheDocument();
  expect(within(dialog).queryByText("Tokens")).not.toBeInTheDocument();
  await user.click(within(dialog).getByRole("switch", { name: "Serve MCP to other agents" }));
  expect(await within(dialog).findByText("Tokens")).toBeInTheDocument();
  expect(calls.find((request) => request.method === "PUT")?.headers.get("Authorization")).toBe("Bearer test-token");
  // The agents hz knows are offered; the name is still typed or picked freely.
  await user.click(within(dialog).getByRole("combobox", { name: "Agent name" }));
  expect(within(dialog).getByRole("option", { name: /Cursor/ })).toBeInTheDocument();
  await user.type(within(dialog).getByRole("combobox", { name: "Agent name" }), "claude-code");
  await user.selectOptions(within(dialog).getByLabelText("May"), "write");
  await user.click(within(dialog).getByRole("button", { name: "Make token" }));
  expect(await within(dialog).findByText("hzmcp_secret-shown-once")).toBeInTheDocument();
  expect(within(dialog).getByRole("button", { name: "Copy token" })).toBeInTheDocument();
  expect(within(dialog).getByRole("button", { name: "Copy the Claude Code command" })).toBeInTheDocument();
  expect(dialog).toHaveTextContent(
    `claude mcp add --transport http hz ${window.location.origin}/mcp --header "Authorization: Bearer hzmcp_secret-shown-once"`,
  );
  await expectAccessible(container);
  await user.click(within(dialog).getByRole("button", { name: "Done" }));
  expect(within(dialog).queryByText("hzmcp_secret-shown-once")).not.toBeInTheDocument();
  expect(await within(dialog).findByText("claude-code")).toBeInTheDocument();
  await user.click(within(dialog).getByRole("button", { name: "Revoke token claude-code" }));
  await waitFor(() => expect(within(dialog).getByText(/No tokens yet/)).toBeInTheDocument());
});

it("says why the switch or a token was refused", async () => {
  mockApi({
    ...shell,
    "/api/_web/mcp": async (request: Request) =>
      request.method === "PUT"
        ? { status: 403, body: { error: "hz.mcp_http is controlled by the environment" } }
        : { enabled: false, tokens: [] },
  });
  const user = userEvent.setup();
  renderAt("/doctor?settings=mcp");
  const dialog = await screen.findByRole("dialog", { name: "Settings" });
  await user.click(await within(dialog).findByRole("switch", { name: "Serve MCP to other agents" }));
  expect(await within(dialog).findByText("hz.mcp_http is controlled by the environment")).toBeInTheDocument();
});

it("shows under each token what its agent changed, and nothing extra for a read token that never tried", async () => {
  const reader = { ...token, id: "ee55ff66", actor: "reader", scope: "read" };
  const quiet = { ...token, id: "0011aabb", actor: "quiet" };
  mockApi({
    ...shell,
    "/api/_web/mcp": { enabled: true, tokens: [token, reader, quiet] },
    "/api/system/write/list": {
      writes: [],
      callers: [
        { caller: "token:ab12cd34", ran: 12, ran_today: 3, refused: 2, last: "2026-11-14T10:00:00Z" },
        { caller: "heinzel:s1", ran: 40, ran_today: 9, refused: 0, last: null },
      ],
      unattended_ran: 0,
    },
  });
  renderAt("/doctor?settings=mcp");
  const dialog = await screen.findByRole("dialog", { name: "Settings" });
  const row = (actor: string) => within(dialog).getByText(actor).closest("li") as HTMLElement;
  await within(dialog).findByText("Changed things 3 times in the last 24 hours, 12 in all. 2 requests did not run.");
  expect(row("claude-code").querySelector("[data-token-writes]")).not.toBeNull();
  expect(row("quiet")).toHaveTextContent("Has changed nothing.");
  expect(row("reader").querySelector("[data-token-writes]")).toBeNull();
  expect(within(dialog).queryByText(/40 in all/)).toBeNull(); // a Heinzel's line is not a token's
});

it("lists the tokens when hz keeps no record of agents' writes", async () => {
  mockApi({ ...shell, "/api/_web/mcp": { enabled: true, tokens: [token] } });
  renderAt("/doctor?settings=mcp");
  const dialog = await screen.findByRole("dialog", { name: "Settings" });
  expect(await within(dialog).findByText("claude-code")).toBeInTheDocument();
  expect(await within(dialog).findByText("Has changed nothing.")).toBeInTheDocument();
});

const harness = (claude: "missing" | "matching" | "conflicting") => ({
  clients: [
    { client: "claude", scope: "user", path: "/home/ada/.claude.json", configuration: claude },
    { client: "codex", scope: "user", path: "/home/ada/.codex/config.toml", configuration: "missing" },
    { client: "cursor", scope: "user", path: "/home/ada/.cursor/mcp.json", configuration: "conflicting" },
  ],
});

it("adds Heinzelmännchen to Claude Code only after showing the file and the entry, and removes it again", async () => {
  let claude: "missing" | "matching" = "missing";
  const change = {
    client: "claude",
    scope: "user",
    path: "/home/ada/.claude.json",
    action: "add",
    server: "heinzel",
    entry: { command: "/opt/hz/python", args: ["-m", "heinzel", "system", "serve", "mcp"] },
    confirm: "sha256:abc",
  };
  const { calls } = mockApi({
    ...shell,
    "/api/_web/mcp": { enabled: false, tokens: [] },
    "/api/_web/mcp/harness": () => harness(claude),
    "/api/_web/mcp/harness/plan": change,
    "/api/_web/mcp/harness/install": () => {
      claude = "matching";
      return { ...harness("matching").clients[0] };
    },
    "/api/_web/mcp/harness/uninstall": () => {
      claude = "missing";
      return { ...harness("missing").clients[0] };
    },
  });
  const user = userEvent.setup();
  const { container } = renderAt("/doctor?settings=mcp");
  const dialog = await screen.findByRole("dialog", { name: "Settings" });
  const tools = await within(dialog).findByRole("region", { name: "Coding tools" });
  expect(within(tools).getByText("Codex")).toBeInTheDocument();
  expect(within(tools).getByText("Set up differently; Heinzelmännchen leaves it")).toBeInTheDocument();
  await user.click(within(tools).getByRole("button", { name: "Add to Claude Code" }));
  const confirm = await screen.findByRole("alertdialog", { name: "Add Heinzelmännchen to Claude Code" });
  expect(confirm).toHaveTextContent("/home/ada/.claude.json");
  expect(confirm).toHaveTextContent("/opt/hz/python -m heinzel system serve mcp");
  expect(calls.some((request) => new URL(request.url).pathname.endsWith("/install"))).toBe(false);
  await expectAccessible(container);
  await user.click(within(confirm).getByRole("button", { name: "Add" }));
  await within(tools).findByText("Set up for you");
  const install = calls.find((request) => new URL(request.url).pathname.endsWith("/install")) as Request;
  expect(await install.clone().json()).toEqual({ client: "claude", confirm: "sha256:abc" });
  await user.click(within(tools).getByRole("button", { name: "Remove from Claude Code" }));
  await within(tools).findByRole("button", { name: "Add to Claude Code" });
});

it("says why a harness could not be changed", async () => {
  mockApi({
    ...shell,
    "/api/_web/mcp": { enabled: false, tokens: [] },
    "/api/_web/mcp/harness": harness("missing"),
    "/api/_web/mcp/harness/plan": { status: 409, body: { error: "/home/ada/.claude.json isn't valid JSON" } },
  });
  const user = userEvent.setup();
  renderAt("/doctor?settings=mcp");
  const tools = await screen.findByRole("region", { name: "Coding tools" });
  await user.click(within(tools).getByRole("button", { name: "Add to Claude Code" }));
  expect(await within(tools).findByRole("alert")).toHaveTextContent("isn't valid JSON");
});

const ready = {
  generation: "g-fictional",
  endpoint: "http://127.0.0.1:8123/mcp",
  state: "ready",
  readiness: "authenticated-initialized",
  ownership: "retained-child",
  descendants: "unverified",
  tools: 3,
};

it("asks the app's own MCP server to start and stop only after confirming, and never claims its processes", async () => {
  let running = false;
  const ops: string[] = [];
  mockApi({
    ...shell,
    "/api/_web/mcp": { enabled: false, tokens: [] },
    "/api/_web/mcp/owned": async (request: Request) => {
      const { op } = (await request.json()) as { op: string };
      ops.push(op);
      if (op === "start") running = true;
      if (op === "stop") running = false;
      if (op === "stop")
        return {
          op,
          state: "stopped",
          receipt: {
            generation: "g-fictional",
            state: "stopped",
            ownedServer: "closed",
            descendants: "unverified",
            forced: false,
            termination: "graceful",
          },
        };
      return running ? { op, state: "ready", receipt: ready } : { op, state: "refused", reason: "not-running" };
    },
  });
  const user = userEvent.setup();
  const { container } = renderAt("/doctor?settings=mcp");
  const owned = await screen.findByRole("region", { name: "The app's own MCP server" });
  expect(await within(owned).findByText("Not running")).toBeInTheDocument();
  await user.click(within(owned).getByRole("button", { name: "Start" }));
  const confirm = await screen.findByRole("alertdialog", { name: "Start the app's own MCP server?" });
  expect(ops).toEqual(["check"]);
  await expectAccessible(container);
  await user.click(within(confirm).getByRole("button", { name: "Start" }));
  expect(await within(owned).findByText("Running at http://127.0.0.1:8123/mcp with 3 tools")).toBeInTheDocument();
  expect(within(owned).getByText("Processes it started itself are not checked.")).toBeInTheDocument();
  await user.click(within(owned).getByRole("button", { name: "Stop" }));
  await user.click(
    within(await screen.findByRole("alertdialog", { name: "Stop the app's own MCP server?" })).getByRole("button", {
      name: "Stop",
    }),
  );
  expect(await within(owned).findByText("Stopped")).toBeInTheDocument();
  expect(within(owned).getByText("Processes it started itself are not checked.")).toBeInTheDocument();
  expect(ops).toEqual(["check", "start", "stop"]);
});

it("says when the app is not there and when starting it is still a preview", async () => {
  let answer: object = { op: "check", state: "unavailable" };
  mockApi({
    ...shell,
    "/api/_web/mcp": { enabled: false, tokens: [] },
    "/api/_web/mcp/owned": () => answer,
  });
  const user = userEvent.setup();
  renderAt("/doctor?settings=mcp");
  const owned = await screen.findByRole("region", { name: "The app's own MCP server" });
  expect(await within(owned).findByText("Open the Heinzel app to use it.")).toBeInTheDocument();
  answer = { op: "start", state: "refused", reason: "preview-off" };
  await user.click(within(owned).getByRole("button", { name: "Start" }));
  await user.click(
    within(await screen.findByRole("alertdialog", { name: "Start the app's own MCP server?" })).getByRole("button", {
      name: "Start",
    }),
  );
  expect(await within(owned).findByText(/Starting it is a preview/)).toBeInTheDocument();
});
