import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { assert, beforeEach, expect, it, vi } from "vitest";
import { requestMenuAction } from "@/about/menu";
import { Providers, queryClient } from "@/app/providers";
import { KEY } from "@/features/runtime/updates/autoUpdateApi";
import { PlanChanged, readUpdatePlan, startUpdate, updateDesktopApp } from "@/features/runtime/updates/controller";
import { pendingSettings } from "@/layout/pendingSettings";
import { type Phase, type PhaseState, resetOperationRun } from "@/lib/operationRun";
import { zoneDateTime } from "@/lib/zoneTime";
import { shell } from "@/test/fixtures";
import { stubMediaMatches } from "@/test/mediaQuery";
import { expectPane, expectReadmeRow } from "@/test/pane";
import { expectAccessible, mockApi } from "@/test/render";
import { renderAt } from "@/test/renderApp";
import { UpdateStatus } from "./UpdateStatus";
import { whenText } from "./updates/updateState";

vi.mock("@/features/runtime/updates/controller", async (load) => ({
  ...(await load<typeof import("@/features/runtime/updates/controller")>()),
  startUpdate: vi.fn(async () => "Verified"),
  readUpdatePlan: vi.fn(),
  updateDesktopApp: vi.fn(async () => undefined),
}));
/** A plan with nothing but Heinzel in it, for the tests that only pass through the confirmation. */
const barePlan = {
  current: "0.1.0",
  latest: "0.2.0",
  core: "",
  desktop: false,
  desktop_running: false,
  daemon: false,
  plugins: [],
  token: "bare-plan",
};
/** Nothing newer, but one plugin follows a branch: an update would ask it again. */
const askAgainPlan = {
  ...barePlan,
  latest: "0.1.0",
  token: "ask-again",
  plugins: [{ distribution: "heinzel-acme", installed: "0.2.0", target: null, action: "refresh" as const, detail: "" }],
};
beforeEach(() => {
  vi.mocked(startUpdate).mockClear();
  vi.mocked(readUpdatePlan).mockReset().mockResolvedValue(barePlan);
  resetOperationRun();
});
const status = {
  current: "0.1.0",
  latest: "0.2.0",
  installed_at: "2026-01-02T12:00:00Z",
  available: true,
  supported: true,
  reason: null,
};

it("opens the update details without installing until the button is chosen", async () => {
  mockApi({ ...shell, "/api/update-status": status });
  const user = userEvent.setup();
  renderAt("/");
  const icon = await screen.findByRole("button", { name: "Heinzelmännchen 0.2.0 is available, warning" });
  expect(icon).toHaveClass("animate-pulse", "text-bad");
  await user.hover(icon);
  expect(startUpdate).not.toHaveBeenCalled();
  await user.click(icon);
  expect(startUpdate).not.toHaveBeenCalled();
  expect(await screen.findByText(/^Last installed:/)).toBeInTheDocument();
  expect(await screen.findByText("Installs Heinzelmännchen 0.2.0, then restarts.")).toBeInTheDocument();
  await expectPane(screen.getByRole("region", { name: "Heinzelmännchen 0.2.0 is available" }));
  await user.click(screen.getByRole("button", { name: "Update to 0.2.0" }));
  await waitFor(() => expect(startUpdate).toHaveBeenCalledTimes(1));
});

it("names the waiting workspace changes before an update can restart the server", async () => {
  mockApi({
    ...shell,
    "/api/update-status": status,
    "/api/heinzel/workspaces": { name: "Lisbon Studio", connections: [] },
  });
  pendingSettings.stage(
    {
      key: "system.notify.draft",
      title: "Drafts",
      value: false,
      text: "false",
      over: "true",
      expected: { section: "system.notify", key: "draft", value: false },
    },
    true,
  );
  const user = userEvent.setup();
  renderAt("/");
  await user.click(await screen.findByRole("button", { name: "Heinzelmännchen 0.2.0 is available, warning" }));
  const preview = await screen.findByText("Changes for Lisbon Studio if Heinzel restarts");
  expect(preview.parentElement).toHaveTextContent("Drafts");
  expect(preview.parentElement).toHaveTextContent("Notifications · Turn off");
  expect(startUpdate).not.toHaveBeenCalled();
});

it("shows inspection guidance without an unusable verify action after a lost acknowledgement", async () => {
  mockApi({ ...shell, "/api/update-status": status });
  sessionStorage.setItem("hz.update.receipt", JSON.stringify({ stage: "uncertain" }));
  try {
    renderAt("/");
    const icon = await screen.findByRole("button", { name: /Update failed.*error/i });
    await userEvent.setup().click(icon);
    expect(await screen.findByRole("alert")).toHaveTextContent("Run hz system info");
    expect(screen.queryByRole("button", { name: "Verify update again" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Update to 0.2.0" })).not.toBeInTheDocument();
    expect(startUpdate).not.toHaveBeenCalled();
  } finally {
    sessionStorage.removeItem("hz.update.receipt");
  }
});

it("keeps a current core neutral because an empty plan cannot establish every plugin is current", async () => {
  mockApi({ ...shell, "/api/update-status": { ...status, latest: status.current, available: false } });
  renderAt("/");
  const icon = await screen.findByRole("button", { name: "Checking for updates…, off" });
  await waitFor(() => {
    expect(icon).not.toHaveClass("text-ok");
    expect(icon).not.toHaveClass("animate-pulse", "text-bad");
  });
  await userEvent.setup().hover(icon);
  expect(await screen.findByText("Couldn't check plugin updates right now")).toBeInTheDocument();
  const expectedDate = zoneDateTime(new Date(status.installed_at));
  expect(expectedDate).toMatch(/, \d\d:\d\d$/);
  expect(screen.getByText(`Last installed: ${expectedDate}`)).toBeInTheDocument();
  expect(screen.queryByText(/is up to date/)).not.toBeInTheDocument();
});

it("labels the explicit full updater as manual when nothing newer is known", async () => {
  mockApi({ ...shell, "/api/update-status": { ...status, latest: status.current, available: false } });
  vi.mocked(readUpdatePlan).mockResolvedValue(askAgainPlan);
  const user = userEvent.setup();
  renderAt("/");
  await user.click(await screen.findByRole("button", { name: "Checking for updates…, off" }));
  expect(startUpdate).not.toHaveBeenCalled();
  expect(await screen.findByText("Nothing newer is known; asks the plugins again.")).toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "Update anyway…" }));
  await waitFor(() => expect(startUpdate).toHaveBeenCalledTimes(1));
  expect(vi.mocked(startUpdate).mock.calls[0]?.[4]).toEqual({ plan: "ask-again", desktop: false });
});

it("reads the plan also when the pane was opened before the installation answered", async () => {
  let answer: (value: unknown) => void = () => {};
  const answered = new Promise((resolve) => {
    answer = resolve;
  });
  mockApi({ ...shell, "/api/update-status": () => answered });
  vi.mocked(readUpdatePlan).mockResolvedValue({ ...barePlan, latest: "0.1.0", token: "nothing" });
  const user = userEvent.setup();
  renderAt("/");
  await user.click(await screen.findByRole("button", { name: "Checking for updates…, off" }));
  expect(readUpdatePlan).not.toHaveBeenCalled();
  // Nothing newer and no release known: only "can update here" changes, and the wait still ends.
  await act(async () => answer({ ...status, latest: null, available: false }));
  await waitFor(() => expect(readUpdatePlan).toHaveBeenCalledTimes(1));
  // The wait ends: nothing would change, so the pane stops saying it is finding out and offers no update.
  await waitFor(() => expect(screen.queryByText(/^Finding out what would be installed/)).not.toBeInTheDocument());
  expect(screen.queryByRole("button", { name: /^(Update|Install|Nothing to install)/ })).not.toBeInTheDocument();
  expect(readUpdatePlan).toHaveBeenCalledTimes(1);
});

it("offers no update button when an update would change nothing", async () => {
  mockApi({ ...shell, "/api/update-status": { ...status, latest: status.current, available: false } });
  vi.mocked(readUpdatePlan).mockResolvedValue({ ...barePlan, latest: "0.1.0", token: "nothing" });
  const user = userEvent.setup();
  renderAt("/");
  await user.click(await screen.findByRole("button", { name: "Checking for updates…, off" }));
  await waitFor(() => expect(readUpdatePlan).toHaveBeenCalledTimes(1));
  await waitFor(() => expect(screen.queryByText(/^Finding out what would be installed/)).not.toBeInTheDocument());
  // Nothing to install is no action: no disabled button stands where a person would look for one, only the check.
  const pane = screen.getByRole("region", { name: "Checking for updates…" });
  const actions = within(pane).getAllByRole("button");
  // Besides the check, only the channel line's own "Change" (Settings → Updates) is a button in the pane.
  expect(actions.map((action) => action.getAttribute("aria-label") ?? action.textContent)).toEqual([
    "Change update channel",
    "Check for updates",
  ]);
  expect(pane).not.toHaveTextContent(/Nothing to install|Installs /);
  expect(startUpdate).not.toHaveBeenCalled();
});

it("shows a manual-install reason instead of overriding a deliberate pin", async () => {
  mockApi({
    ...shell,
    "/api/update-status": { ...status, supported: false, reason: "Deliberate pin: update it where installed." },
  });
  const user = userEvent.setup();
  renderAt("/");
  await user.click(await screen.findByRole("button", { name: "Heinzelmännchen 0.2.0 is available, warning" }));
  expect(await screen.findByText(/Deliberate pin/)).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Update to 0.2.0" })).not.toBeInTheDocument();
  expect(startUpdate).not.toHaveBeenCalled();
});

it("reports an installer failure and never retries installation without another click", async () => {
  mockApi({ ...shell, "/api/update-status": status });
  vi.mocked(startUpdate).mockRejectedValueOnce(new Error("Installer failed before changing hz."));
  const user = userEvent.setup();
  renderAt("/");
  await user.click(await screen.findByRole("button", { name: "Heinzelmännchen 0.2.0 is available, warning" }));
  await user.click(screen.getByRole("button", { name: "Update to 0.2.0" }));
  // The popover and the operation dialog that showed its steps both say why.
  await waitFor(() =>
    expect(screen.getAllByRole("alert").map((alert) => alert.textContent)).toEqual([
      expect.stringContaining("Installer failed before changing hz."),
      expect.stringContaining("Installer failed before changing hz."),
    ]),
  );
  expect(startUpdate).toHaveBeenCalledTimes(1);
});

it("does not claim to be up to date or invent an installation date when those facts are unavailable", async () => {
  mockApi({ ...shell, "/api/update-status": { ...status, latest: null, installed_at: null, available: false } });
  renderAt("/");
  const icon = await screen.findByRole("button", { name: "Checking for updates…, off" });
  await userEvent.setup().hover(icon);
  expect(await screen.findByRole("region", { name: "Checking for updates…" })).toBeInTheDocument();
  // An unknown date is left out, not announced as "unavailable".
  expect(screen.queryByText(/Installation date|Last installed|unavailable/)).not.toBeInTheDocument();
  expect(screen.queryByText("Up to date")).not.toBeInTheDocument();
});

it("does not call a deliberately pinned install up to date", async () => {
  mockApi({
    ...shell,
    "/api/update-status": {
      ...status,
      latest: status.current,
      available: false,
      supported: false,
      reason: "Deliberate pin.",
    },
  });
  renderAt("/");
  await userEvent.setup().click(await screen.findByRole("button", { name: "Checking for updates…, off" }));
  expect(screen.getByText("Deliberate pin.")).toBeInTheDocument();
  expect(screen.queryByText("Up to date")).not.toBeInTheDocument();
});

it("opens details before updating with a fine pointer too", async () => {
  stubMediaMatches(() => true);
  mockApi({ ...shell, "/api/update-status": status });
  const user = userEvent.setup();
  renderAt("/");
  const icon = await screen.findByRole("button", { name: "Heinzelmännchen 0.2.0 is available, warning" });
  await user.hover(icon);
  await user.click(icon);
  expect(startUpdate).not.toHaveBeenCalled();
  await user.click(screen.getByRole("button", { name: "Update to 0.2.0" }));
  await waitFor(() => expect(startUpdate).toHaveBeenCalledTimes(1));
});

const autoUpdate = {
  section: "hz",
  key: "auto_update",
  value: true,
  default: true,
  source: "default",
  env: "HZ_AUTO_UPDATE",
  description: "Installs new versions of hz and its plugins by itself.",
  json_schema: { type: "boolean", title: "Automatic updates", default: true, "x-live": true },
};
const config = { files: [], settings: [autoUpdate], plugins: [] };

it("has the Automatic updates switch, on by default, which saves the same setting as Settings", async () => {
  const { calls } = mockApi({
    ...shell,
    "/api/update-status": status,
    "/api/system/config/show": config,
    "/api/system/config/set": "/home/mira/.config/hz/hz.toml",
    "/api/auto-update": { phase: "idle", development: null },
  });
  const user = userEvent.setup();
  renderAt("/");
  await user.click(await screen.findByRole("button", { name: "Heinzelmännchen 0.2.0 is available, warning" }));
  const toggle = await screen.findByRole("switch", { name: "Automatic updates" });
  await waitFor(() => expect(toggle).toBeEnabled());
  expect(toggle).toHaveAttribute("aria-checked", "true");
  expect(screen.queryByText(/after a 30-second warning you can postpone/)).not.toBeInTheDocument();
  await user.click(toggle);
  await waitFor(() =>
    expect(calls.find((call) => call.url.includes("/system/config/set"))?.url).toContain("key=hz.auto_update"),
  );
});

it("disables the footer switch and says why while hz runs from a source checkout", async () => {
  mockApi({
    ...shell,
    "/api/update-status": status,
    "/api/system/config/show": config,
    "/api/auto-update": { phase: "off", development: "Updates are managed by your source checkout." },
  });
  const user = userEvent.setup();
  renderAt("/");
  await user.click(await screen.findByRole("button", { name: "Heinzelmännchen 0.2.0 is available, warning" }));
  const toggle = await screen.findByRole("switch", { name: "Automatic updates" });
  await waitFor(() => expect(toggle).toBeDisabled());
  expect(toggle).toHaveAttribute("aria-checked", "false");
  expect(screen.getByText("Updates are managed by your source checkout.")).toBeInTheDocument();
});

it("disables the footer switch and says so while update checks are off", async () => {
  const line = "Update checks are off, so hz neither looks for updates nor installs them by itself.";
  mockApi({
    ...shell,
    "/api/update-status": status,
    "/api/system/config/show": config,
    "/api/auto-update": { phase: "off", development: null, held: line },
  });
  const user = userEvent.setup();
  renderAt("/");
  await user.click(await screen.findByRole("button", { name: "Heinzelmännchen 0.2.0 is available, warning" }));
  const toggle = await screen.findByRole("switch", { name: "Automatic updates" });
  await waitFor(() => expect(toggle).toBeDisabled());
  expect(toggle).toHaveAttribute("aria-checked", "false");
  expect(screen.getByText(line)).toBeInTheDocument();
});

it("names each plugin from git or a folder and lets a person update it", async () => {
  mockApi({
    ...shell,
    "/api/update-status": status,
    "/api/system/config/show": config,
    "/api/system/plugin/refresh": {
      distribution: "heinzel-crm",
      state: "ready",
      source: "git",
      message: "ready",
      restart_required: false,
    },
    "/api/auto-update": {
      phase: "idle",
      development: null,
      held: null,
      by_hand: ["heinzel-crm"],
      holds: [{ name: "heinzel-crm", why: "source", how: "git" }],
    },
  });
  const user = userEvent.setup();
  renderAt("/");
  await user.click(await screen.findByRole("button", { name: "Heinzelmännchen 0.2.0 is available, warning" }));
  expect(await screen.findByText("heinzel-crm from git: you update it yourself")).toBeInTheDocument();
  expect(await screen.findByRole("button", { name: "Update heinzel-crm" })).toBeInTheDocument();
});

it("offers and looks for nothing for a plugin at one commit of a repository", async () => {
  const { calls } = mockApi({
    ...shell,
    "/api/update-status": status,
    "/api/system/config/show": config,
    "/api/auto-update": {
      phase: "idle",
      development: null,
      held: null,
      by_hand: [],
      holds: [{ name: "heinzel-crm", why: "source", how: "commit" }],
    },
  });
  const user = userEvent.setup();
  renderAt("/");
  await user.click(await screen.findByRole("button", { name: "Heinzelmännchen 0.2.0 is available, warning" }));
  expect(await screen.findByText("heinzel-crm from git stays at the commit you installed")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Update heinzel-crm" })).not.toBeInTheDocument();
  expect(screen.queryByText(/Skipped by auto updates/)).not.toBeInTheDocument();
  expect(calls.some((call) => call.url.includes("/api/system/plugin/refresh"))).toBe(false);
});

it("says it could not look for a plugin whose repository was not read", async () => {
  mockApi({
    ...shell,
    "/api/update-status": status,
    "/api/system/config/show": config,
    "/api/auto-update": {
      phase: "idle",
      development: null,
      held: null,
      holds: [{ name: "heinzel-crm", why: "source", how: "unread", reason: "Its repository can't be read." }],
    },
  });
  const user = userEvent.setup();
  renderAt("/");
  await user.click(await screen.findByRole("button", { name: "Heinzelmännchen 0.2.0 is available, warning" }));
  expect(await screen.findByText("heinzel-crm from git: couldn't look for a newer release")).toBeInTheDocument();
  expect(screen.getByText("Its repository can't be read.")).toHaveClass("text-muted-foreground");
  expect(screen.queryByText(/stays at the commit/)).not.toBeInTheDocument();
});

const plan = {
  enabled: true,
  reason: null,
  phase: "idle",
  version: "0.1.0",
  core: null,
  plugins: {},
  seconds_left: null,
  apply_at: null,
  next_window_at: null,
  postponements: 0,
  message: null,
};

const examplePlugin = {
  distribution: "heinzel-example",
  installed: "1.0.0",
  target: "2.0.0",
  action: "update" as const,
  detail: "",
};
it.each([
  [
    "plugin only",
    false,
    { "heinzel-example": "2.0.0" },
    "1 plugin update installs soon",
    "To skip the wait: installs heinzel-example 2.0.0, then restarts.",
    "Install now",
  ],
  [
    "core only",
    true,
    {},
    "0.2.0 installs by itself soon",
    "To skip the wait: installs Heinzelmännchen 0.2.0, then restarts.",
    "Install 0.2.0 now",
  ],
  [
    "core and plugin",
    true,
    { "heinzel-example": "2.0.0" },
    "0.2.0 and 1 plugin update install soon",
    "To skip the wait: installs Heinzelmännchen 0.2.0 and heinzel-example 2.0.0, then restarts.",
    "Install 0.2.0 now",
  ],
] as const)(
  "shows %s cached news without mutating on inspection",
  async (_name, core, plugins, headline, line, button) => {
    const { calls } = mockApi({
      ...shell,
      "/api/update-status": { ...status, available: core, latest: core ? status.latest : status.current },
      "/api/auto-update": { ...plan, phase: "waiting", core: core ? "0.2.0" : null, core_checked: true, plugins },
    });
    vi.mocked(readUpdatePlan).mockResolvedValue({
      ...barePlan,
      latest: core ? "0.2.0" : "0.1.0",
      plugins: Object.keys(plugins).length ? [examplePlugin] : [],
    });
    renderAt("/");
    await userEvent.setup().click(await screen.findByRole("button", { name: `${headline}, warning` }));
    // The headline, the line above the button and the button name the same target.
    expect(await screen.findByText(line)).toBeInTheDocument();
    const action = screen.getByRole("button", { name: button });
    expect(action).toBeEnabled();
    // Automatic updates are in charge: the click is an option, drawn without the outline of a needed action.
    expect(action.className).not.toMatch(/\bborder\b/);
    expect(startUpdate).not.toHaveBeenCalled();
    expect(
      calls
        .filter((call) => /\/(auto-update|update-status)$/.test(new URL(call.url).pathname))
        .every((call) => call.method === "GET"),
    ).toBe(true);
  },
);

it.each([
  { state: "empty", answer: plan },
  { state: "disabled", answer: { ...plan, phase: "off", enabled: false } },
  { state: "failed", answer: { status: 503, body: {} } },
])("does not label the update plan current when its state is $state", async ({ answer }) => {
  mockApi({
    ...shell,
    "/api/update-status": { ...status, latest: status.current, available: false },
    "/api/auto-update": answer,
  });
  vi.mocked(readUpdatePlan).mockResolvedValue(askAgainPlan);
  renderAt("/");
  await userEvent.setup().click(await screen.findByRole("button", { name: "Checking for updates…, off" }));
  expect(screen.queryByText(/up to date/)).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Update to 0.2.0" })).not.toBeInTheDocument();
  const manual = await screen.findByRole("button", { name: "Update anyway…" });
  // Switches stay in the body; the action sits in the bottom row under the divider (design/README.md).
  expect(manual.closest("[data-pane-actions]")).toHaveClass("border-t");
  for (const toggle of screen.queryAllByRole("switch")) expect(toggle.closest("[data-pane-actions]")).toBeNull();
  expect(startUpdate).not.toHaveBeenCalled();
});

it("observes the live plan instead of the indefinitely cached installation facts", async () => {
  mockApi({
    ...shell,
    "/api/update-status": { ...status, latest: status.current, available: false },
    "/api/auto-update": plan,
  });
  const client = queryClient();
  client.setQueryData([...KEY, "held", null], { ...plan, plugins: { "heinzel-old": "9.0.0" } });
  client.setQueryData(KEY, plan);
  render(
    <Providers client={client}>
      <UpdateStatus />
    </Providers>,
  );
  await userEvent.setup().click(await screen.findByRole("button", { name: "Checking for updates…, off" }));
  expect(screen.queryByText(/heinzel-old/)).not.toBeInTheDocument();
  await act(async () => {
    client.setQueryData(KEY, { ...plan, plugins: { "heinzel-example": "2.0.0" } });
  });
  expect(await screen.findByText("heinzel-example 2.0.0 installs by itself")).toBeInTheDocument();
  expect(screen.getByRole("region", { name: "1 plugin update installs soon" })).toBeInTheDocument();
  expect(await screen.findByRole("button", { name: "Install 0.2.0 now" })).toBeInTheDocument();
  expect(startUpdate).not.toHaveBeenCalled();
});

it("asks the server for no plan while the pane is closed, and reads a fresh one when it opens again", async () => {
  mockApi({
    ...shell,
    "/api/update-status": { ...status, latest: status.current, available: false },
    "/api/auto-update": plan,
  });
  const client = queryClient();
  client.setQueryData(KEY, plan);
  render(
    <Providers client={client}>
      <UpdateStatus />
    </Providers>,
  );
  const user = userEvent.setup();
  const icon = await screen.findByRole("button", { name: "Checking for updates…, off" });
  await user.click(icon);
  await waitFor(() => expect(readUpdatePlan).toHaveBeenCalledTimes(1));
  await user.keyboard("{Escape}");
  await waitFor(() => expect(screen.queryByRole("region")).not.toBeInTheDocument());
  // News arrives while nobody looks: reading the plan is server work, which would hold back the countdown.
  await act(async () => {
    client.setQueryData(KEY, { ...plan, phase: "countdown", core: "0.2.0", seconds_left: 30 });
  });
  await screen.findByRole("button", { name: /^0\.2\.0 installs by itself/ });
  expect(readUpdatePlan).toHaveBeenCalledTimes(1);
  await user.click(screen.getByRole("button", { name: /^0\.2\.0 installs by itself/ }));
  await waitFor(() => expect(readUpdatePlan).toHaveBeenCalledTimes(2));
});

it.each(["button", "menu"] as const)("refreshes failed plugin news when the %s requests a check", async (action) => {
  let currentPlan = { ...plan, plugins_checked: false };
  const { calls } = mockApi({
    ...shell,
    "/api/update-status": { ...status, latest: status.current, available: false },
    "/api/auto-update": () => currentPlan,
    "/api/auto-update/check": (request: Request) => {
      expect(request.method).toBe("POST");
      currentPlan = { ...plan, plugins_checked: true, plugins: { "heinzel-example": "2.0.0" } };
      return currentPlan;
    },
  });
  const user = userEvent.setup();
  renderAt("/");
  const icon = await screen.findByRole("button", { name: "Checking for updates…, off" });
  if (action === "button") {
    await user.click(icon);
    expect(await screen.findByText("Couldn't check plugin updates right now")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Check for updates" }));
  } else {
    await user.hover(icon);
    expect(await screen.findByText("Couldn't check plugin updates right now")).toBeInTheDocument();
    act(() => requestMenuAction("updates"));
  }
  expect(await screen.findByText("heinzel-example 2.0.0 installs by itself")).toBeInTheDocument();
  expect(screen.queryByText("Couldn't check plugin updates right now")).not.toBeInTheDocument();
  expect(calls.filter((call) => call.url.endsWith("/api/auto-update/check"))).toHaveLength(1);
});

it("spins the check icon from the click until the check finishes, then stops", async () => {
  let finish: () => void = () => {};
  const done = new Promise<void>((resolve) => {
    finish = resolve;
  });
  mockApi({
    ...shell,
    "/api/update-status": status,
    "/api/auto-update/check": async () => {
      await done;
      return { ...plan, plugins_checked: true };
    },
  });
  const user = userEvent.setup();
  renderAt("/");
  await user.click(await screen.findByRole("button", { name: "Heinzelmännchen 0.2.0 is available, warning" }));
  const button = await screen.findByRole("button", { name: "Check for updates" });
  expect(button.querySelector("svg")).not.toHaveAttribute("data-spinning");
  await user.click(button);
  await waitFor(() => expect(button.querySelector("svg")).toHaveAttribute("data-spinning"));
  expect(button.querySelector("svg")).toHaveClass("motion-safe:animate-spin");
  finish();
  await waitFor(() => expect(button.querySelector("svg")).not.toHaveAttribute("data-spinning"));
});

it("stops the check icon and shows the error when the check fails", async () => {
  mockApi({
    ...shell,
    "/api/update-status": status,
    "/api/auto-update/check": { status: 503, body: {} },
  });
  const user = userEvent.setup();
  renderAt("/");
  await user.click(await screen.findByRole("button", { name: "Heinzelmännchen 0.2.0 is available, warning" }));
  const button = await screen.findByRole("button", { name: "Check for updates" });
  await user.click(button);
  expect(await screen.findByRole("alert")).toHaveTextContent(
    "The check for updates did not finish. Automatic updates answered 503.",
  );
  expect(button.querySelector("svg")).not.toHaveAttribute("data-spinning");
});

it("shows why the check could not ask", async () => {
  mockApi({
    ...shell,
    "/api/update-status": status,
    "/api/auto-update/check": { status: 503, body: { error: "GitHub didn't answer in time." } },
  });
  const user = userEvent.setup();
  renderAt("/");
  await user.click(await screen.findByRole("button", { name: "Heinzelmännchen 0.2.0 is available, warning" }));
  await user.click(await screen.findByRole("button", { name: "Check for updates" }));
  expect(await screen.findByRole("alert")).toHaveTextContent(
    "The check for updates did not finish. GitHub didn't answer in time.",
  );
});

const lookedAt = "2026-01-02T12:00:00Z";

it.each([
  ["looked", { checked_at: "2026-01-02T12:05:00Z" }, "Checked a moment ago."],
  [
    "got no answer for plugins",
    { checked_at: "2026-01-02T12:05:00Z", plugins_checked: false },
    "Checked a moment ago, but not everything answered.",
  ],
  [
    "did not look again",
    { checked_at: lookedAt },
    `Not checked again. The last check was at ${whenText(new Date(lookedAt), new Date())}.`,
  ],
  ["never looked", { checked_at: null }, "No check ran."],
])("turns the icon, then says first that the server %s", async (_name, answer, line) => {
  let finish: () => void = () => {};
  const done = new Promise<void>((resolve) => {
    finish = resolve;
  });
  const before = { ...plan, plugins_checked: true, checked_at: answer.checked_at === null ? null : lookedAt };
  let current: Record<string, unknown> = before;
  mockApi({
    ...shell,
    "/api/update-status": status,
    "/api/auto-update": () => current,
    "/api/auto-update/check": async () => {
      await done;
      current = { ...before, ...answer };
      return current;
    },
  });
  const user = userEvent.setup();
  renderAt("/");
  await user.click(await screen.findByRole("button", { name: "Heinzelmännchen 0.2.0 is available, warning" }));
  const pane = await screen.findByRole("region", { name: "Heinzelmännchen 0.2.0 is available" });
  const live = within(pane).getByRole("status");
  expect(within(live).queryByText(line)).not.toBeInTheDocument();
  const button = within(pane).getByRole("button", { name: "Check for updates" });
  await user.click(button);
  await waitFor(() => expect(button.querySelector("svg")).toHaveAttribute("data-spinning"));
  finish();
  expect(await within(live).findByText(line)).toBeInTheDocument();
  expect(live.querySelector("p")).toHaveTextContent(line);
  expect(button.querySelector("svg")).not.toHaveAttribute("data-spinning");
});

const planWith = {
  enabled: true,
  reason: null,
  phase: "idle",
  version: "0.1.0",
  core: null,
  plugins: { notes: "1.2.0" },
};
const checked = {
  ...planWith,
  core: "0.2.0",
  core_checked: true,
  plugins_checked: true,
  seconds_left: null,
  apply_at: null,
};
const READY = "0.2.0 and 1 plugin update install soon";

type Report = (phases: Phase[]) => void;
const steps = (...states: PhaseState[]): Phase[] =>
  ["Heinzel", "notes"].map((label, index) => ({ id: label, label, state: states[index] ?? "pending" }));

async function openWhileUpdating(run: (report: Report) => Promise<string>) {
  mockApi({ ...shell, "/api/update-status": status, "/api/auto-update": checked });
  vi.mocked(startUpdate).mockImplementationOnce(async (_signal, _onPhase, _transport, report) =>
    run(report ?? (() => {})),
  );
  const user = userEvent.setup();
  const view = renderAt("/");
  await user.click(await screen.findByRole("button", { name: `${READY}, warning` }));
  await user.click(await screen.findByRole("button", { name: "Install 0.2.0 now" }));
  return view;
}

it("draws the steps the head reports as segments while core and plugins update, and passes axe", async () => {
  const view = await openWhileUpdating(async (report) => {
    report(steps("done", "running"));
    return new Promise<string>(() => {});
  });
  const bar = await screen.findByRole("progressbar", { name: "Update progress" });
  expect(bar).toHaveAttribute("max", "2");
  expect(bar).toHaveAttribute("value", "1");
  expect(screen.getByText("Heinzel: done")).toBeInTheDocument();
  expect(screen.getByText("notes: in progress")).toBeInTheDocument();
  await expectAccessible(view.container);
});

it("shows a failed step as failed and keeps the bar next to the error", async () => {
  await openWhileUpdating(async (report) => {
    report(steps("done", "failed"));
    throw new Error("Installer failed before changing hz.");
  });
  expect((await screen.findAllByText("Installer failed before changing hz.")).length).toBeGreaterThan(0);
  expect(await screen.findByRole("progressbar", { name: "Update progress" })).toHaveAttribute("value", "1");
  expect(screen.getByText("notes: failed")).toBeInTheDocument();
});

it("shows no bar before an update runs", async () => {
  mockApi({ ...shell, "/api/update-status": status, "/api/auto-update": checked });
  const user = userEvent.setup();
  renderAt("/");
  await user.click(await screen.findByRole("button", { name: `${READY}, warning` }));
  await screen.findByRole("button", { name: "Install 0.2.0 now" });
  expect(screen.queryByRole("progressbar")).not.toBeInTheDocument();
});

const updatePlan = {
  current: "0.1.0",
  latest: "0.2.0",
  core: "hz 0.1.0 → 0.2.0.",
  desktop: true,
  desktop_running: false,
  daemon: false,
  token: "shown-plan",
  plugins: [
    {
      distribution: "heinzel-weather",
      installed: "0.5.3",
      target: "0.5.4",
      action: "update" as const,
      detail: "Pinned to d71fdfd90152; moves to release 0.5.4, to the commit of its release tag.",
    },
    { distribution: "heinzel-clock", installed: "0.9.7", target: null, action: "current" as const, detail: "" },
    {
      distribution: "heinzel-acme",
      installed: "0.2.0",
      target: null,
      action: "kept" as const,
      detail: "Pinned to e6315377ced6, which names no release to follow; an update leaves it as it is.",
    },
  ],
};

async function openUpdates() {
  mockApi({ ...shell, "/api/update-status": status });
  vi.mocked(readUpdatePlan).mockResolvedValue(updatePlan);
  const user = userEvent.setup();
  renderAt("/");
  await user.click(await screen.findByRole("button", { name: "Heinzelmännchen 0.2.0 is available, warning" }));
  return user;
}

it("installs the plan the button named with one click, without reading it again", async () => {
  const user = await openUpdates();
  vi.mocked(startUpdate).mockImplementationOnce(() => new Promise(() => {}));
  const button = await screen.findByRole("button", { name: "Update to 0.2.0" });
  expect(screen.getByText("Installs Heinzelmännchen 0.2.0 and heinzel-weather 0.5.4, then restarts.")).toBeVisible();
  await user.click(button);
  await screen.findByRole("dialog");
  expect(startUpdate).toHaveBeenCalledTimes(1);
  // One plan: the one the pane read when it opened is the one the button named and the one that is sent.
  expect(readUpdatePlan).toHaveBeenCalledTimes(1);
  expect(vi.mocked(startUpdate).mock.calls[0]?.[4]).toEqual({ plan: "shown-plan", desktop: true });
});

it.each(["0.2.0", "0.9.94", "1.0.0rc1"])(
  "names version %s on the button and sends the plan of that same version",
  async (version) => {
    mockApi({ ...shell, "/api/update-status": { ...status, latest: version } });
    // The token stands for the plan: here it carries the version, so label and request can be compared.
    vi.mocked(readUpdatePlan).mockResolvedValue({ ...barePlan, latest: version, token: `plan-for-${version}` });
    const user = userEvent.setup();
    renderAt("/");
    await user.click(await screen.findByRole("button", { name: `Heinzelmännchen ${version} is available, warning` }));
    const button = await screen.findByRole("button", { name: `Update to ${version}` });
    expect(screen.getByText(`Installs Heinzelmännchen ${version}, then restarts.`)).toBeVisible();
    const labelled = button.textContent?.replace("Update to ", "");
    await user.click(button);
    await waitFor(() => expect(startUpdate).toHaveBeenCalledTimes(1));
    expect(vi.mocked(startUpdate).mock.calls[0]?.[4]).toEqual({ plan: `plan-for-${labelled}`, desktop: false });
  },
);

const autoOn = {
  enabled: true,
  reason: null,
  phase: "idle",
  version: "0.1.0",
  core: null,
  plugins: {},
  seconds_left: null,
  apply_at: null,
  next_window_at: null,
  postponements: 0,
  message: "hz is up to date: 0.1.0, updated automatically.",
  core_held: "0.1.5",
  core_checked: true,
  plugins_checked: true,
  checked_at: "2026-01-02T12:00:00Z",
};
const WAITING = "You have 0.1.0 · 0.2.0 is waiting";
// 0.1.5 is the release the server asked about; it skipped 0.2.0 as too new without asking for its verdict.
const WHY = "It is too new; they wait some hours first. Nothing to do.";

it("says before the click that automatic updates hold the target, and installs only after a confirmation", async () => {
  mockApi({ ...shell, "/api/update-status": status, "/api/auto-update": autoOn });
  const user = userEvent.setup();
  renderAt("/");
  await user.click(await screen.findByRole("button", { name: `${WAITING}, off` }));
  const pane = await screen.findByRole("region", { name: WAITING });
  expect(within(pane).getByText("Automatic updates don't install 0.2.0 yet")).toBeVisible();
  expect(within(pane).getByText(WHY)).toBeVisible();
  // One state, said once: no "up to date" beside it, never the release 0.2.0 replaced, and no claim about safety
  // checks the server did not ask for.
  expect(pane).not.toHaveTextContent(/up to date|0\.1\.5|held back|by hand|safety|on its way/);
  const button = await within(pane).findByRole("button", { name: "Install 0.2.0 now…" });
  // Nobody has to act here: the button is an option, not the outlined lead of a pane that needs a click.
  expect(button.className).not.toMatch(/\bborder\b/);
  expect(within(pane).getByText("To skip the wait: installs Heinzelmännchen 0.2.0, then restarts.")).toBeVisible();
  // Why they hold it is said once, above; the line at the button only adds what the click asks.
  expect(within(pane).getAllByText(/Automatic updates don't install 0\.2\.0 yet/)).toHaveLength(1);
  expect(within(pane).getByText("You confirm first.")).toBeVisible();
  await expectPane(pane);
  await user.click(button);
  const dialog = await screen.findByRole("dialog");
  expect(dialog).toHaveAccessibleName("Install 0.2.0 before automatic updates do?");
  // The dialog gives the same reason as the pane, in the same words.
  expect(dialog).toHaveTextContent(WHY);
  expect(dialog).toHaveTextContent("Installs Heinzelmännchen 0.2.0, then restarts.");
  expect(startUpdate).not.toHaveBeenCalled();
  await user.click(within(dialog).getByRole("button", { name: "Install 0.2.0 now" }));
  await waitFor(() => expect(startUpdate).toHaveBeenCalledTimes(1));
  expect(vi.mocked(startUpdate).mock.calls[0]?.[4]).toEqual({ plan: "bare-plan", desktop: false });
});

it("installs nothing when the confirmation of an unchecked release is cancelled", async () => {
  mockApi({ ...shell, "/api/update-status": status, "/api/auto-update": autoOn });
  const user = userEvent.setup();
  renderAt("/");
  await user.click(await screen.findByRole("button", { name: `${WAITING}, off` }));
  await user.click(await screen.findByRole("button", { name: "Install 0.2.0 now…" }));
  const dialog = await screen.findByRole("dialog");
  await user.click(within(dialog).getByRole("button", { name: "Cancel" }));
  await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  expect(startUpdate).not.toHaveBeenCalled();
});

it("shows the details from the same plan as the button and honors the desktop choice on one click", async () => {
  const user = await openUpdates();
  await user.click(screen.getByText("Review update details"));
  const changes = await screen.findByRole("list", { name: "This update changes" });
  const changed = within(changes).getAllByRole("listitem");
  expect(changed.map((item) => item.querySelector("span")?.textContent)).toEqual([
    "Heinzelmännchen 0.1.0 → 0.2.0",
    "heinzel-weather 0.5.3 → 0.5.4",
  ]);
  // A pin that moves with the update is said before the click, in the server's words, under its plugin.
  expect(changed[1]).toHaveTextContent(
    "Pinned to d71fdfd90152; moves to release 0.5.4, to the commit of its release tag.",
  );
  // No paragraph per plugin: the ones already newest are one collapsed line.
  expect(screen.getByText("1 plugin already newest")).toBeInTheDocument();
  const newest = screen.getByText("1 plugin already newest").closest("details");
  assert(newest);
  expect(newest).toHaveTextContent("heinzel-clock 0.9.7");
  const [kept] = within(screen.getByRole("list", { name: "Plugins that stay" })).getAllByRole("listitem");
  expect(kept).toHaveTextContent("heinzel-acme: stays at 0.2.0");
  expect(kept).toHaveTextContent("Pinned to e6315377ced6, which names no release to follow");
  expect(screen.queryByText(/Updates Heinzelmännchen and every plugin/)).not.toBeInTheDocument();
  const desktop = screen.getByRole("switch", { name: "Also update the desktop app" });
  expect(desktop).toBeChecked();
  const details = changes.closest("details");
  assert(details);
  await expectAccessible(details);
  await user.click(desktop);
  expect(startUpdate).not.toHaveBeenCalled();
  await user.click(screen.getByRole("button", { name: "Update to 0.2.0" }));
  await waitFor(() => expect(startUpdate).toHaveBeenCalledTimes(1));
  expect(readUpdatePlan).toHaveBeenCalledTimes(1);
  expect(vi.mocked(startUpdate).mock.calls[0]?.[4]).toEqual({ plan: "shown-plan", desktop: false });
});

it("opens the details onto facts it already has, also while the plan is still read", async () => {
  mockApi({ ...shell, "/api/update-status": status, "/api/auto-update": autoOn });
  vi.mocked(readUpdatePlan).mockReturnValue(new Promise(() => {}));
  const user = userEvent.setup();
  renderAt("/");
  await user.click(await screen.findByRole("button", { name: `${WAITING}, off` }));
  await user.click(screen.getByText("Review update details"));
  const facts = within(screen.getByRole("list", { name: "Versions and checks" })).getAllByRole("listitem");
  expect(facts.map((fact) => fact.textContent)).toEqual([
    "Installed: 0.1.0",
    "Newest: 0.2.0 · does not install by itself yet",
    "It checks by itself about every 30 minutes.",
  ]);
  // The wait is bounded and said in words, once; the button can't be used until the target is known.
  expect(screen.getAllByText(/^Finding out what would be installed/)).toHaveLength(1);
  expect(screen.getByText("Finding out what would be installed (up to 30 seconds)…")).toBeVisible();
  expect(screen.getByRole("button", { name: "Update" })).toBeDisabled();
  expect(startUpdate).not.toHaveBeenCalled();
});

it.each([
  ["a failed request", new Error("GitHub could not be reached."), "GitHub could not be reached."],
  ["no answer in time", new DOMException("signal timed out", "TimeoutError"), "No answer after 30 seconds."],
])("says in words that the plan can't be read after %s, and reads it again on a check", async (_name, error, why) => {
  mockApi({ ...shell, "/api/update-status": status, "/api/auto-update/check": { ...autoOn, core_held: null } });
  // Opening the pane reads the plan, and so does opening the details after a failure: both fail here.
  vi.mocked(readUpdatePlan).mockRejectedValueOnce(error).mockRejectedValueOnce(error);
  const user = userEvent.setup();
  renderAt("/");
  await user.click(await screen.findByRole("button", { name: "Heinzelmännchen 0.2.0 is available, warning" }));
  const said = `Couldn't find out what would be installed: ${why} Check for updates tries again.`;
  const alert = await screen.findByText(said);
  expect(alert).toBeVisible();
  // Announced once, by the line's own live region.
  expect(alert.closest("[aria-live]")).toHaveAttribute("aria-live", "polite");
  expect(alert).not.toHaveAttribute("role");
  // Nothing can be installed while the target is unknown: there is no update button, only the check.
  expect(screen.queryByRole("button", { name: /^(Update|Install)/ })).not.toBeInTheDocument();
  await user.click(screen.getByText("Review update details"));
  const details = screen.getByText("Review update details").closest("details");
  assert(details);
  // Said once, in words, with the way to try again; the details keep to the facts and do not repeat it.
  await waitFor(() => expect(readUpdatePlan).toHaveBeenCalledTimes(2));
  expect(await screen.findAllByText(said)).toHaveLength(1);
  expect(within(details).queryByRole("alert")).not.toBeInTheDocument();
  expect(within(details).getByRole("list", { name: "Versions and checks" })).toBeVisible();
  await user.click(screen.getByRole("button", { name: "Check for updates" }));
  expect(await screen.findByRole("button", { name: /^Update to 0\.2\.0/ })).toBeEnabled();
  expect(screen.queryByText(said)).not.toBeInTheDocument();
  expect(readUpdatePlan).toHaveBeenCalledTimes(3);
  expect(startUpdate).not.toHaveBeenCalled();
});

it("refuses a click when what would be installed changed, shows it, and waits for a fresh click", async () => {
  const user = await openUpdates();
  const changed = { ...updatePlan, latest: "0.3.0", core: "hz 0.1.0 → 0.3.0.", token: "server-plan" };
  vi.mocked(startUpdate).mockRejectedValueOnce(
    new PlanChanged("The plan changed since it was shown, so nothing was changed. This is the plan now.", changed),
  );
  await user.click(await screen.findByRole("button", { name: "Update to 0.2.0" }));
  // Nothing was installed: the pane says why, and the button now names the version that appeared.
  expect(await screen.findByText("What would be installed changed. Review it, then update.")).toBeInTheDocument();
  // Nothing failed: the headline says that nothing was installed, not "Update failed".
  expect(screen.getByRole("region", { name: "Nothing was installed" })).toBeInTheDocument();
  expect(screen.queryByText("Update failed")).not.toBeInTheDocument();
  expect(await screen.findByText("Heinzelmännchen 0.1.0 → 0.3.0")).toBeInTheDocument();
  expect(vi.mocked(startUpdate).mock.calls[0]?.[4]).toEqual({ plan: "shown-plan", desktop: true });
  resetOperationRun();
  await user.click(await screen.findByRole("button", { name: "Update to 0.3.0" }));
  await waitFor(() => expect(startUpdate).toHaveBeenCalledTimes(2));
  expect(vi.mocked(startUpdate).mock.calls[1]?.[4]).toEqual({ plan: "server-plan", desktop: true });
});

const following = (value: string) => ({
  ...autoUpdate,
  key: "update_channel",
  value,
  default: "stable",
  env: "HZ_UPDATE_CHANNEL",
});

it("names main's build on the button, never a stable version, and sends that plan", async () => {
  mockApi({
    ...shell,
    "/api/update-status": status,
    "/api/system/config/show": { ...config, settings: [autoUpdate, following("main")] },
    "/api/auto-update": { ...autoOn, core_held: null, message: null },
  });
  const core = "hz 0.1.0 moves to the newest commit of main.";
  vi.mocked(readUpdatePlan).mockResolvedValue({ ...updatePlan, core, token: "channel-plan" });
  const user = userEvent.setup();
  renderAt("/");
  const headline = "A newer build is available · install it here";
  await user.click(await screen.findByRole("button", { name: new RegExp(`^${headline}, `) }));
  const pane = await screen.findByRole("region", { name: headline });
  const button = await within(pane).findByRole("button", { name: "Get the newest main build" });
  // The click does not install the stable release the plan's `latest` names: no line of the pane says it would.
  expect(
    within(pane).getByText(
      "Installs the newest main build of Heinzelmännchen and heinzel-weather 0.5.4, then restarts.",
    ),
  ).toBeVisible();
  expect(pane).not.toHaveTextContent(/(Heinzelmännchen|→|to|Install) 0\.2\.0/);
  await user.click(within(pane).getByText("Review update details"));
  expect(await within(pane).findByText(core)).toBeVisible();
  expect(pane).not.toHaveTextContent("0.1.0 → 0.2.0");
  await user.click(button);
  await waitFor(() => expect(startUpdate).toHaveBeenCalledTimes(1));
  expect(vi.mocked(startUpdate).mock.calls[0]?.[4]).toEqual({ plan: "channel-plan", desktop: true });
});

it("names on Dev the version that passed its tests and the one left out, and sends that plan", async () => {
  const leftOut = "0.3.0rc2 did not pass its tests, so it is left out.";
  mockApi({
    ...shell,
    "/api/update-status": { ...status, latest: "0.3.0rc1" },
    "/api/system/config/show": { ...config, settings: [autoUpdate, following("dev")] },
    "/api/auto-update": { ...autoOn, core_held: null, message: null },
  });
  const plan = { ...updatePlan, latest: "0.3.0rc1", target: "0.3.0rc1", core: "hz 0.1.0 → 0.3.0rc1" };
  vi.mocked(readUpdatePlan).mockResolvedValue({ ...plan, left_out: leftOut, token: "dev-plan" });
  const user = userEvent.setup();
  renderAt("/");
  const headline = "You have 0.1.0 · 0.3.0rc1 is waiting";
  await user.click(await screen.findByRole("button", { name: new RegExp(`^${headline}, `) }));
  const pane = await screen.findByRole("region", { name: headline });
  // The plan asked for the tests itself: the button installs at once and needs no second yes.
  const button = await within(pane).findByRole("button", { name: "Install 0.3.0rc1 now" });
  expect(within(pane).getByText(leftOut)).toBeVisible();
  expect(pane).not.toHaveTextContent("Skips its tests");
  await user.click(button);
  await waitFor(() => expect(startUpdate).toHaveBeenCalledTimes(1));
  expect(vi.mocked(startUpdate).mock.calls[0]?.[4]).toEqual({ plan: "dev-plan", desktop: true });
});

it("never says up to date over a button that names a newer version: the headline follows the plan", async () => {
  // Kept from Stable, just before the change to Dev. Reading the plan makes the server keep what Dev has.
  const now = new Date().toISOString();
  const asked = { ...status, checked_at: now, last_ok_at: now, check_failed: false };
  let kept = { ...asked, latest: "0.0.9", available: false };
  mockApi({
    ...shell,
    "/api/update-status": () => kept,
    "/api/system/config/show": { ...config, settings: [autoUpdate, following("dev")] },
    "/api/auto-update": { ...autoOn, enabled: false, core_checked: false, core_held: null, message: null },
  });
  vi.mocked(readUpdatePlan).mockImplementation(async () => {
    kept = { ...asked, latest: "0.3.0rc1", available: true };
    return { ...updatePlan, latest: "0.3.0rc1", target: "0.3.0rc1", core: "hz 0.1.0 → 0.3.0rc1" };
  });
  const user = userEvent.setup();
  renderAt("/");
  await user.click(await screen.findByRole("button", { name: /^Heinzelmännchen 0\.1\.0 is up to date/ }));
  expect(await screen.findByRole("button", { name: /0\.3\.0rc1$/ })).toBeEnabled();
  expect(await screen.findByRole("region", { name: /0\.3\.0rc1/ })).toBeVisible();
  expect(screen.queryByText(/is up to date/)).not.toBeInTheDocument();
});

it("offers no install before the settings say which channel hz follows", async () => {
  // On main the plan's `latest` is the newest stable release, which a click does not install.
  let answer: (value: unknown) => void = () => {};
  const answered = new Promise((resolve) => {
    answer = resolve;
  });
  mockApi({ ...shell, "/api/update-status": status, "/api/system/config/show": () => answered });
  vi.mocked(readUpdatePlan).mockResolvedValue(updatePlan);
  const user = userEvent.setup();
  renderAt("/");
  await user.click(await screen.findByRole("button", { name: "Heinzelmännchen 0.2.0 is available, warning" }));
  await waitFor(() => expect(readUpdatePlan).toHaveBeenCalledTimes(1));
  expect(await screen.findByText("Finding out what would be installed (up to 30 seconds)…")).toBeVisible();
  expect(screen.getByRole("button", { name: "Update" })).toBeDisabled();
  expect(screen.queryByRole("button", { name: /0\.2\.0$/ })).not.toBeInTheDocument();
  expect(screen.queryByText(/^Installs /)).not.toBeInTheDocument();
  await act(async () => answer({ ...config, settings: [autoUpdate, following("main")] }));
  expect(await screen.findByRole("button", { name: "Get the newest main build" })).toBeEnabled();
  expect(screen.queryByRole("button", { name: /Update to 0\.2\.0/ })).not.toBeInTheDocument();
  expect(startUpdate).not.toHaveBeenCalled();
});

it("offers no install, and says why, when the settings can't be read", async () => {
  mockApi({
    ...shell,
    "/api/update-status": status,
    "/api/system/config/show": () => Promise.reject(new Error("Settings are unavailable.")),
  });
  vi.mocked(readUpdatePlan).mockResolvedValue(updatePlan);
  const user = userEvent.setup();
  render(
    <Providers client={queryClient()}>
      <UpdateStatus />
    </Providers>,
  );
  await user.click(await screen.findByRole("button", { name: "Heinzelmännchen 0.2.0 is available, warning" }));
  expect(await screen.findByText(/^Couldn't find out what would be installed: /, {}, { timeout: 8000 })).toBeVisible();
  expect(screen.queryByRole("button", { name: /^(Update|Install|Get)/ })).not.toBeInTheDocument();
  expect(startUpdate).not.toHaveBeenCalled();
});

it("says the server's words when it installs nothing and sends no new plan", async () => {
  const user = await openUpdates();
  vi.mocked(startUpdate).mockRejectedValueOnce(
    new Error("The plan changed since it was shown, so nothing was changed. This is the plan now."),
  );
  await user.click(await screen.findByRole("button", { name: "Update to 0.2.0" }));
  await waitFor(() =>
    expect(screen.getAllByRole("alert").some((alert) => alert.textContent?.includes("The plan changed"))).toBe(true),
  );
  expect(startUpdate).toHaveBeenCalledTimes(1);
});

it("says when the desktop app is older than the server and updates it with one button", async () => {
  vi.mocked(updateDesktopApp).mockClear();
  const current = { ...status, latest: status.current, available: false };
  mockApi({
    ...shell,
    "/api/update-status": { ...current, desktop: { version: "0.0.9", variant: "native", behind: true } },
  });
  const user = userEvent.setup();
  renderAt("/");
  // The desktop app is the only thing behind: the headline says so, once.
  const icon = await screen.findByRole("button", { name: /^Desktop app 0\.0\.9 is older than 0\.1\.0/ });
  expect(icon).toHaveClass("animate-pulse", "text-bad");
  await user.click(icon);
  expect(await screen.findAllByText("Desktop app 0.0.9 is older than 0.1.0")).toHaveLength(1);
  expect(updateDesktopApp).not.toHaveBeenCalled();
  await user.click(screen.getByRole("button", { name: "Update desktop app" }));
  expect(updateDesktopApp).toHaveBeenCalledTimes(1);
  expect(await screen.findByText(/Updating the desktop app/)).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Update desktop app" })).not.toBeInTheDocument();
  expect(startUpdate).not.toHaveBeenCalled();
});

it.each([
  ["today", 0],
  ["on another day", 1],
])("says why the desktop app's update waits and when hz tries again (%s)", async (_when, days) => {
  const next = new Date();
  next.setDate(next.getDate() + days);
  next.setHours(14, 32, 0, 0);
  mockApi({
    ...shell,
    "/api/update-status": {
      ...status,
      latest: status.current,
      available: false,
      desktop: {
        version: "0.0.9",
        variant: "native",
        behind: true,
        held: true,
        waits_for: "GitHub's limit for requests without a login is used up on this network.",
        next_try_at: next.toISOString(),
      },
    },
  });
  const user = userEvent.setup();
  renderAt("/");
  await user.click(await screen.findByRole("button", { name: /^Desktop app 0\.0\.9 is older than 0\.1\.0/ }));
  const day = next.toLocaleDateString("en", { month: "short", day: "numeric" });
  expect(await screen.findByText(/used up on this network\./)).toHaveTextContent(
    `Heinzelmännchen tries again by itself after ${days ? `${day}, ` : ""}14:32.`,
  );
  expect(screen.getByRole("button", { name: "Update desktop app" })).toBeInTheDocument(); // a person still may
});

it("offers no desktop update when the desktop app is current", async () => {
  const current = { ...status, latest: status.current, available: false };
  mockApi({
    ...shell,
    "/api/update-status": { ...current, desktop: { version: "0.1.0", variant: "electron", behind: false } },
  });
  renderAt("/");
  await userEvent.setup().click(await screen.findByRole("button", { name: "Checking for updates…, off" }));
  expect(screen.queryByRole("button", { name: "Update desktop app" })).not.toBeInTheDocument();
  expect(screen.queryByText(/^Desktop app .* is older than/)).not.toBeInTheDocument();
});

it.each(["native", "electron"])(
  "leaves the %s restart countdown reachable after the update dialog closes",
  async (variant) => {
    vi.stubGlobal("heinzelDesktop", { clientOS: "macOS", clientFlavor: variant });
    const platform = vi.spyOn(navigator, "platform", "get").mockReturnValue("MacIntel");
    localStorage.removeItem("hz.update.desktopCountdown");
    mockApi({
      ...shell,
      "/api/auto-update": { enabled: true, phase: "idle", version: status.current },
      "/api/update-status": { ...status, idle: true, desktop: { version: "0.0.9", variant, behind: true } },
    });
    try {
      const user = userEvent.setup();
      renderAt("/");
      await user.click(await screen.findByRole("button", { name: /0\.2\.0 is available/ }));
      await user.click(screen.getByRole("button", { name: "Update to 0.2.0" }));
      const result = await screen.findByRole("dialog", { name: "Updated Heinzelmännchen and its plugins" });
      expect(screen.queryByRole("timer")).not.toBeInTheDocument();
      await user.click(within(result).getByRole("button", { name: "Done" }));
      expect(await screen.findByRole("timer")).toBeInTheDocument();
      await user.click(screen.getByRole("button", { name: "Cancel restart" }));
      expect(updateDesktopApp).not.toHaveBeenCalled();
    } finally {
      localStorage.removeItem("hz.update.desktopCountdown");
      platform.mockRestore();
      vi.unstubAllGlobals();
    }
  },
);

it.each(["native", "electron"])("suppresses the %s restart while the update outcome is uncertain", async (variant) => {
  vi.stubGlobal("heinzelDesktop", { clientOS: "macOS", clientFlavor: variant });
  const platform = vi.spyOn(navigator, "platform", "get").mockReturnValue("MacIntel");
  localStorage.removeItem("hz.update.desktopCountdown");
  mockApi({
    ...shell,
    "/api/auto-update": { enabled: true, phase: "idle", version: status.current },
    "/api/update-status": { ...status, idle: true, desktop: { version: "0.0.9", variant, behind: true } },
  });
  vi.mocked(startUpdate).mockImplementationOnce(async () => {
    sessionStorage.setItem("hz.update.receipt", JSON.stringify({ stage: "uncertain" }));
    throw new Error("Update outcome is uncertain.");
  });
  try {
    const user = userEvent.setup();
    renderAt("/");
    await user.click(await screen.findByRole("button", { name: /0\.2\.0 is available/ }));
    await user.click(screen.getByRole("button", { name: "Update to 0.2.0" }));
    const dialog = await screen.findByRole("dialog");
    expect(await within(dialog).findByRole("alert")).toHaveTextContent("Update outcome is uncertain.");
    await user.click(
      within(within(dialog).getByRole("group", { name: "Actions" })).getByRole("button", { name: "Close" }),
    );
    expect(screen.queryByRole("timer")).not.toBeInTheDocument();
    expect(updateDesktopApp).not.toHaveBeenCalled();
  } finally {
    sessionStorage.removeItem("hz.update.receipt");
    localStorage.removeItem("hz.update.desktopCountdown");
    platform.mockRestore();
    vi.unstubAllGlobals();
  }
});

it("counts down to the app's restart while a daemon job runs, which that restart leaves alone", async () => {
  vi.useFakeTimers({ toFake: ["Date"] }); // the countdown stands, however slow the machine
  vi.stubGlobal("heinzelDesktop", { clientOS: "macOS", clientFlavor: "native" });
  const desktop = { version: "0.0.9", variant: "native", behind: true };
  mockApi({
    ...shell,
    "/api/auto-update": { enabled: true, phase: "idle", version: status.current },
    "/api/update-status": { ...status, idle: false, app_idle: true, desktop },
  });
  try {
    renderAt("/");
    expect(await screen.findByRole("timer")).toHaveTextContent("30s");
  } finally {
    vi.useRealTimers();
    localStorage.removeItem("hz.update.desktopCountdown");
    vi.unstubAllGlobals();
  }
});

it.each(["native", "electron"])("offers a manual restart in the %s footer after cancel", async (clientFlavor) => {
  vi.useFakeTimers({ toFake: ["Date"] }); // the countdown stands, however slow the machine
  vi.stubGlobal("heinzelDesktop", { ...(clientFlavor === "native" ? { clientOS: "macOS" } : {}), clientFlavor });
  const platform = vi.spyOn(navigator, "platform", "get").mockReturnValue("MacIntel");
  vi.mocked(updateDesktopApp).mockClear();
  mockApi({
    ...shell,
    "/api/auto-update": { enabled: true, phase: "idle", version: status.current },
    "/api/update-status": {
      ...status,
      available: false,
      idle: true,
      desktop: { version: "0.0.9", variant: clientFlavor, behind: true },
    },
  });
  const user = userEvent.setup();
  try {
    renderAt("/");
    expect(await screen.findByRole("timer")).toHaveTextContent("30s");
    await user.click(screen.getByRole("button", { name: "Cancel restart" }));
    expect(updateDesktopApp).not.toHaveBeenCalled();
    await user.click(screen.getByRole("button", { name: /Desktop app out of date/ }));
    await user.click(screen.getByRole("button", { name: "Restart to update" }));
    expect(updateDesktopApp).toHaveBeenCalledWith(expect.any(AbortSignal), false);
  } finally {
    vi.useRealTimers();
    localStorage.removeItem("hz.update.desktopCountdown");
    platform.mockRestore();
    vi.unstubAllGlobals();
  }
});

it("announces a check result through one live region for the whole pane", async () => {
  mockApi({ ...shell, "/api/update-status": status });
  renderAt("/");
  await userEvent
    .setup()
    .click(await screen.findByRole("button", { name: "Heinzelmännchen 0.2.0 is available, warning" }));
  const pane = await screen.findByRole("region", { name: "Heinzelmännchen 0.2.0 is available" });
  await within(pane).findByText("Couldn't check plugin updates right now");
  const regions = within(pane).getAllByRole("status");
  expect(regions).toHaveLength(1);
  expect(regions[0]).toHaveTextContent("Couldn't check plugin updates right now");
});

it("matches its README row: headline, switch, target line; divider; [Update to X] [check again] (43q.2)", async () => {
  mockApi({ ...shell, "/api/update-status": status });
  renderAt("/");
  await userEvent
    .setup()
    .click(await screen.findByRole("button", { name: "Heinzelmännchen 0.2.0 is available, warning" }));
  const pane = await screen.findByRole("region", { name: "Heinzelmännchen 0.2.0 is available" });
  await within(pane).findByRole("button", { name: "Update to 0.2.0" });
  expectReadmeRow(pane, "Update to 0.2.0", ["Check for updates"]);
});
