import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { assert, beforeEach, expect, it, vi } from "vitest";
import { requestMenuAction } from "@/about/menu";
import { Providers, queryClient } from "@/app/providers";
import { KEY } from "@/features/runtime/updates/autoUpdateApi";
import { PlanChanged, readUpdatePlan, startUpdate, updateDesktopApp } from "@/features/runtime/updates/controller";
import { type Phase, type PhaseState, resetOperationRun } from "@/lib/operationRun";
import { zoneDateTime } from "@/lib/zoneTime";
import { shell } from "@/test/fixtures";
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
  const icon = await screen.findByRole("button", { name: "Updates available, warning" });
  expect(icon).toHaveClass("animate-pulse", "text-bad");
  await user.hover(icon);
  expect(startUpdate).not.toHaveBeenCalled();
  await user.click(icon);
  expect(startUpdate).not.toHaveBeenCalled();
  expect(await screen.findByText(/^Last installed:/)).toBeInTheDocument();
  expect(screen.getByText("Heinzelmännchen 0.2.0 is available")).toBeInTheDocument();
  await expectPane(screen.getByRole("region", { name: "Updates available" }));
  await user.click(screen.getByRole("button", { name: "Update now" }));
  await waitFor(() => expect(startUpdate).toHaveBeenCalledTimes(1));
});

it("shows inspection guidance without an unusable verify action after a lost acknowledgement", async () => {
  mockApi({ ...shell, "/api/update-status": status });
  sessionStorage.setItem("hz.update.receipt", JSON.stringify({ stage: "uncertain" }));
  try {
    renderAt("/");
    const icon = await screen.findByRole("button", { name: /Updates available.*error/i });
    await userEvent.setup().click(icon);
    expect(await screen.findByRole("alert")).toHaveTextContent("Run hz system info");
    expect(screen.queryByRole("button", { name: "Verify update again" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Update now" })).not.toBeInTheDocument();
    expect(startUpdate).not.toHaveBeenCalled();
  } finally {
    sessionStorage.removeItem("hz.update.receipt");
  }
});

it("keeps a current core neutral because an empty plan cannot establish every plugin is current", async () => {
  mockApi({ ...shell, "/api/update-status": { ...status, latest: status.current, available: false } });
  renderAt("/");
  const icon = await screen.findByRole("button", { name: "Updates, off" });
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

it("labels the explicit full updater as manual when no cached update is known", async () => {
  mockApi({ ...shell, "/api/update-status": { ...status, latest: status.current, available: false } });
  const user = userEvent.setup();
  renderAt("/");
  await user.click(await screen.findByRole("button", { name: "Updates, off" }));
  expect(startUpdate).not.toHaveBeenCalled();
  await user.click(screen.getByRole("button", { name: "Update anyway…" }));
  await waitFor(() => expect(startUpdate).toHaveBeenCalledTimes(1));
});

it("shows a manual-install reason instead of overriding a deliberate pin", async () => {
  mockApi({
    ...shell,
    "/api/update-status": { ...status, supported: false, reason: "Deliberate pin: update it where installed." },
  });
  const user = userEvent.setup();
  renderAt("/");
  await user.click(await screen.findByRole("button", { name: "Updates available, warning" }));
  expect(await screen.findByText(/Deliberate pin/)).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Update now" })).not.toBeInTheDocument();
  expect(startUpdate).not.toHaveBeenCalled();
});

it("reports an installer failure and never retries installation without another click", async () => {
  mockApi({ ...shell, "/api/update-status": status });
  vi.mocked(startUpdate).mockRejectedValueOnce(new Error("Installer failed before changing hz."));
  const user = userEvent.setup();
  renderAt("/");
  await user.click(await screen.findByRole("button", { name: "Updates available, warning" }));
  await user.click(screen.getByRole("button", { name: "Update now" }));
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
  const icon = await screen.findByRole("button", { name: "Updates, off" });
  await userEvent.setup().hover(icon);
  expect(await screen.findByText("Checking for updates…")).toBeInTheDocument();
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
  await userEvent.setup().click(await screen.findByRole("button", { name: "Updates, off" }));
  expect(screen.getByText("Deliberate pin.")).toBeInTheDocument();
  expect(screen.queryByText("Up to date")).not.toBeInTheDocument();
});

it("opens details before updating with a fine pointer too", async () => {
  const original = window.matchMedia;
  const match = vi.spyOn(window, "matchMedia").mockImplementation((query) => ({ ...original(query), matches: true }));
  mockApi({ ...shell, "/api/update-status": status });
  const user = userEvent.setup();
  renderAt("/");
  const icon = await screen.findByRole("button", { name: "Updates available, warning" });
  await user.hover(icon);
  await user.click(icon);
  expect(startUpdate).not.toHaveBeenCalled();
  await user.click(screen.getByRole("button", { name: "Update now" }));
  await waitFor(() => expect(startUpdate).toHaveBeenCalledTimes(1));
  match.mockRestore();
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
  await user.click(await screen.findByRole("button", { name: "Updates available, warning" }));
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
  await user.click(await screen.findByRole("button", { name: "Updates available, warning" }));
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
  await user.click(await screen.findByRole("button", { name: "Updates available, warning" }));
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
  await user.click(await screen.findByRole("button", { name: "Updates available, warning" }));
  expect(await screen.findByText("heinzel-crm from git: you update it yourself")).toBeInTheDocument();
  expect(await screen.findByRole("button", { name: "Update heinzel-crm" })).toBeInTheDocument();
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

it.each([
  ["plugin only", false, { "heinzel-example": "2.0.0" }, "heinzel-example 2.0.0 is available"],
  ["core only", true, {}, "Heinzelmännchen 0.2.0 is available"],
  ["core and plugin", true, { "heinzel-example": "2.0.0" }, "heinzel-example 2.0.0 is available"],
] as const)("shows %s cached news without mutating on inspection", async (_name, core, plugins, line) => {
  const { calls } = mockApi({
    ...shell,
    "/api/update-status": { ...status, available: core, latest: core ? status.latest : status.current },
    "/api/auto-update": { ...plan, plugins },
  });
  renderAt("/");
  await userEvent.setup().click(await screen.findByRole("button", { name: "Updates available, warning" }));
  expect(await screen.findByText(line)).toBeInTheDocument();
  expect(
    screen.getByRole("button", { name: core && Object.keys(plugins).length ? "Update all" : "Update now" }),
  ).toBeInTheDocument();
  expect(startUpdate).not.toHaveBeenCalled();
  expect(
    calls
      .filter((call) => /\/(auto-update|update-status)$/.test(new URL(call.url).pathname))
      .every((call) => call.method === "GET"),
  ).toBe(true);
});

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
  renderAt("/");
  await userEvent.setup().click(await screen.findByRole("button", { name: "Updates, off" }));
  expect(screen.queryByText(/up to date/)).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Update now" })).not.toBeInTheDocument();
  const manual = screen.getByRole("button", { name: "Update anyway…" });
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
  await userEvent.setup().click(await screen.findByRole("button", { name: "Updates, off" }));
  expect(screen.queryByText(/heinzel-old/)).not.toBeInTheDocument();
  await act(async () => {
    client.setQueryData(KEY, { ...plan, plugins: { "heinzel-example": "2.0.0" } });
  });
  expect(await screen.findByText("heinzel-example 2.0.0 is available")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Update now" })).toBeInTheDocument();
  expect(startUpdate).not.toHaveBeenCalled();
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
  const icon = await screen.findByRole("button", { name: "Updates, off" });
  if (action === "button") {
    await user.click(icon);
    expect(await screen.findByText("Couldn't check plugin updates right now")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Check for updates" }));
  } else {
    await user.hover(icon);
    expect(await screen.findByText("Couldn't check plugin updates right now")).toBeInTheDocument();
    act(() => requestMenuAction("updates"));
  }
  expect(await screen.findByText("heinzel-example 2.0.0 is available")).toBeInTheDocument();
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
  await user.click(await screen.findByRole("button", { name: "Updates available, warning" }));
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
  await user.click(await screen.findByRole("button", { name: "Updates available, warning" }));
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
  await user.click(await screen.findByRole("button", { name: "Updates available, warning" }));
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
  await user.click(await screen.findByRole("button", { name: "Updates available, warning" }));
  const pane = await screen.findByRole("region", { name: "Updates available" });
  const live = within(pane).getByRole("status");
  await within(pane).findByText("Heinzelmännchen 0.2.0 is available");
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
const checked = { ...planWith, core_checked: true, plugins_checked: true, seconds_left: null, apply_at: null };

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
  await user.click(await screen.findByRole("button", { name: /Updates available/ }));
  await screen.findByText("Heinzelmännchen 0.2.0 is available");
  await user.click(screen.getByRole("button", { name: /Update all/ }));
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
  await user.click(await screen.findByRole("button", { name: /Updates available/ }));
  await screen.findByText("Heinzelmännchen 0.2.0 is available");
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
  await user.click(await screen.findByRole("button", { name: "Updates available, warning" }));
  return user;
}

it("starts from one click and keeps the same dialog when the plan is ready", async () => {
  const user = await openUpdates();
  let finishPlan: () => void = () => {};
  const plan = new Promise<typeof updatePlan>((resolve) => {
    finishPlan = () => resolve(updatePlan);
  });
  vi.mocked(readUpdatePlan).mockReturnValueOnce(plan);
  vi.mocked(startUpdate).mockImplementationOnce(() => new Promise(() => {}));

  await user.click(screen.getByRole("button", { name: "Update now" }));
  const dialog = await screen.findByRole("dialog");
  expect(dialog).toHaveTextContent("Reading what would change");
  expect(startUpdate).not.toHaveBeenCalled();

  await act(async () => finishPlan());
  expect(screen.getAllByRole("dialog")).toEqual([dialog]);
  expect(within(dialog).queryByRole("button", { name: "Agree and update" })).not.toBeInTheDocument();
  expect(startUpdate).toHaveBeenCalledTimes(1);
  expect(vi.mocked(startUpdate).mock.calls[0]?.[4]).toEqual({ plan: "shown-plan", desktop: true });
});

it("shows the optional preview and honors the desktop preference on a single install click", async () => {
  const user = await openUpdates();
  await user.click(screen.getByText("Review update details"));
  expect(await screen.findByText("Heinzelmännchen: 0.1.0 → 0.2.0")).toBeInTheDocument();
  const plugins = screen.getByRole("list", { name: "Plugins" });
  const [weather, clock, kept] = within(plugins).getAllByRole("listitem");
  expect(weather).toHaveTextContent("heinzel-weather: 0.5.3 → 0.5.4");
  expect(weather).toHaveTextContent("Pinned to d71fdfd90152; moves to release 0.5.4");
  expect(clock).toHaveTextContent("heinzel-clock: already newest (0.9.7)");
  expect(kept).toHaveTextContent("heinzel-acme: stays at 0.2.0");
  expect(kept).toHaveTextContent("Pinned to e6315377ced6, which names no release to follow");
  const desktop = screen.getByRole("switch", { name: "Also update the desktop app" });
  expect(desktop).toBeChecked();
  const details = plugins.closest("details");
  assert(details);
  await expectAccessible(details);
  await user.click(desktop);
  expect(startUpdate).not.toHaveBeenCalled();
  await user.click(screen.getByRole("button", { name: "Update now" }));
  await waitFor(() => expect(startUpdate).toHaveBeenCalledTimes(1));
  expect(readUpdatePlan).toHaveBeenCalledTimes(2);
  expect(vi.mocked(startUpdate).mock.calls[0]?.[4]).toEqual({ plan: "shown-plan", desktop: false });
});

it("reads the optional preview again after a failed request without installing", async () => {
  const user = await openUpdates();
  vi.mocked(readUpdatePlan).mockRejectedValueOnce(new Error("GitHub could not be reached."));
  const summary = screen.getByText("Review update details");
  await user.click(summary);
  const details = summary.closest("details");
  assert(details);
  expect(await within(details).findByRole("alert")).toBeVisible();
  await user.click(summary);
  await waitFor(() => expect(details).not.toHaveAttribute("open"));
  await user.click(summary);
  expect(await within(details).findByText("Heinzelmännchen: 0.1.0 → 0.2.0")).toBeVisible();
  expect(within(details).queryByRole("alert")).not.toBeInTheDocument();
  expect(readUpdatePlan).toHaveBeenCalledTimes(2);
  expect(startUpdate).not.toHaveBeenCalled();
});

it("shows a changed preview and waits for a fresh install click", async () => {
  const user = await openUpdates();
  const changed = { ...updatePlan, latest: "0.3.0", core: "hz 0.1.0 → 0.3.0.", token: "new-plan" };
  vi.mocked(readUpdatePlan).mockResolvedValueOnce(updatePlan).mockResolvedValue(changed);
  await user.click(screen.getByText("Review update details"));
  await screen.findByText("Heinzelmännchen: 0.1.0 → 0.2.0");
  await user.click(screen.getByRole("button", { name: "Update now" }));
  expect(await screen.findByText("Heinzelmännchen: 0.1.0 → 0.3.0")).toBeVisible();
  const plugins = screen.getByRole("list", { name: "Plugins" });
  const [weather, , kept] = within(plugins).getAllByRole("listitem");
  expect(weather).toHaveTextContent("Pinned to d71fdfd90152; moves to release 0.5.4");
  expect(kept).toHaveTextContent("Pinned to e6315377ced6, which names no release to follow");
  expect(screen.getByRole("switch", { name: "Also update the desktop app" })).toBeChecked();
  const details = plugins.closest("details");
  assert(details);
  await expectAccessible(details);
  expect(startUpdate).not.toHaveBeenCalled();
  await user.click(screen.getByRole("button", { name: "Update now" }));
  await waitFor(() => expect(startUpdate).toHaveBeenCalledTimes(1));
  expect(vi.mocked(startUpdate).mock.calls[0]?.[4]).toEqual({ plan: "new-plan", desktop: true });
});

it("shows a failed plan in the update dialog without installing", async () => {
  const user = await openUpdates();
  vi.mocked(readUpdatePlan).mockRejectedValueOnce(new Error("GitHub could not be reached."));
  await user.click(screen.getByRole("button", { name: "Update now" }));
  const dialog = await screen.findByRole("dialog");
  expect(await within(dialog).findByRole("alert")).toHaveTextContent(
    "The update plan couldn't be read, so nothing was changed. GitHub could not be reached.",
  );
  expect(startUpdate).not.toHaveBeenCalled();
});

it("says that the plan changed when the server installs nothing because a release appeared", async () => {
  const user = await openUpdates();
  vi.mocked(startUpdate).mockRejectedValueOnce(
    new Error("The plan changed since it was shown, so nothing was changed. This is the plan now."),
  );
  await user.click(screen.getByRole("button", { name: "Update now" }));
  await waitFor(() =>
    expect(screen.getAllByRole("alert").some((alert) => alert.textContent?.includes("The plan changed"))).toBe(true),
  );
  expect(startUpdate).toHaveBeenCalledTimes(1);
});

it("shows the server's new plan when a release appeared after the plan was read", async () => {
  const user = await openUpdates();
  const changed = { ...updatePlan, latest: "0.3.0", core: "hz 0.1.0 → 0.3.0.", token: "server-plan" };
  vi.mocked(readUpdatePlan).mockResolvedValueOnce(updatePlan).mockResolvedValue(changed);
  vi.mocked(startUpdate).mockRejectedValueOnce(
    new PlanChanged("The plan changed since it was shown, so nothing was changed. This is the plan now.", changed),
  );
  await user.click(screen.getByRole("button", { name: "Update now" }));
  expect(await screen.findByText("Heinzelmännchen: 0.1.0 → 0.3.0")).toBeVisible();
  await user.click(screen.getByRole("button", { name: "Update now" }));
  await waitFor(() => expect(startUpdate).toHaveBeenCalledTimes(2));
  expect(vi.mocked(startUpdate).mock.calls[1]?.[4]).toEqual({ plan: "server-plan", desktop: true });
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
  const icon = await screen.findByRole("button", { name: /Updates available/ });
  expect(icon).toHaveClass("animate-pulse", "text-bad");
  await user.click(icon);
  expect(await screen.findByText("Desktop app 0.0.9 is older than 0.1.0")).toBeInTheDocument();
  expect(updateDesktopApp).not.toHaveBeenCalled();
  await user.click(screen.getByRole("button", { name: "Update desktop app" }));
  expect(updateDesktopApp).toHaveBeenCalledTimes(1);
  expect(await screen.findByText(/Updating the desktop app/)).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Update desktop app" })).not.toBeInTheDocument();
  expect(startUpdate).not.toHaveBeenCalled();
});

it("offers no desktop update when the desktop app is current", async () => {
  const current = { ...status, latest: status.current, available: false };
  mockApi({
    ...shell,
    "/api/update-status": { ...current, desktop: { version: "0.1.0", variant: "electron", behind: false } },
  });
  renderAt("/");
  await userEvent.setup().click(await screen.findByRole("button", { name: "Updates, off" }));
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
      await user.click(await screen.findByRole("button", { name: /Updates available/ }));
      await user.click(screen.getByRole("button", { name: "Update now" }));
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
    await user.click(await screen.findByRole("button", { name: /Updates available/ }));
    await user.click(screen.getByRole("button", { name: "Update now" }));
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

it.each(["native", "electron"])("offers a manual restart in the %s footer after cancel", async (clientFlavor) => {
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
    localStorage.removeItem("hz.update.desktopCountdown");
    platform.mockRestore();
    vi.unstubAllGlobals();
  }
});

it("announces a check result through one live region for the whole pane", async () => {
  mockApi({ ...shell, "/api/update-status": status });
  renderAt("/");
  await userEvent.setup().click(await screen.findByRole("button", { name: "Updates available, warning" }));
  const pane = await screen.findByRole("region", { name: "Updates available" });
  await within(pane).findByText("Heinzelmännchen 0.2.0 is available");
  const regions = within(pane).getAllByRole("status");
  expect(regions).toHaveLength(1);
  expect(regions[0]).toHaveTextContent("Heinzelmännchen 0.2.0 is available");
});

it("matches its README row: status lines, switch; divider; [Update now] [check again] (43q.2)", async () => {
  mockApi({ ...shell, "/api/update-status": status });
  renderAt("/");
  await userEvent.setup().click(await screen.findByRole("button", { name: "Updates available, warning" }));
  const pane = await screen.findByRole("region", { name: "Updates available" });
  await within(pane).findByText("Heinzelmännchen 0.2.0 is available");
  expectReadmeRow(pane, "Update now", ["Check for updates"]);
});
