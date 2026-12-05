import { expect, it } from "vitest";
import type { AutoUpdateStatus } from "./autoUpdateApi";
import type { UpdateStatus } from "./controller";
import { describe, type Inputs } from "./updateState";

const now = new Date("2026-11-07T10:40:00");
const at = (time: string) => new Date(`2026-11-07T${time}:00`).toISOString();
const status: UpdateStatus = {
  current: "0.9.27",
  latest: "0.9.27",
  installed_at: null,
  available: false,
  supported: true,
  checked_at: at("10:32"),
  last_ok_at: at("10:32"),
  check_failed: false,
  reason: null,
};
const plan: AutoUpdateStatus = {
  enabled: true,
  reason: null,
  phase: "idle",
  version: "0.9.27",
  core: null,
  plugins: {},
  seconds_left: null,
  apply_at: null,
  next_window_at: null,
  postponements: 0,
  message: null,
  holds: [],
  checked_at: at("10:32"),
  core_checked: true,
  plugins_checked: true,
};
const base: Inputs = {
  status,
  statusFailed: false,
  plan,
  planFailed: false,
  now,
  phase: null,
  message: null,
  problem: null,
};
const texts = (input: Partial<Inputs>) => describe({ ...base, ...input }).rows.map((row) => row.text);

it("is green only when a fresh check confirmed Heinzel and the plugins", () => {
  const view = describe(base);
  expect(view.tone).toBe("ok");
  expect(view.allCurrent).toBe(true);
  expect(texts({})).toEqual(["Heinzelmännchen 0.9.27 is up to date · 10:32"]);
});

it("stays neutral when the plugins were not confirmed", () => {
  for (const patch of [
    { plan: { ...plan, plugins_checked: false } },
    { plan: { ...plan, plugins_checked: null } },
    { plan: { ...plan, phase: "off" as const, reason: "Automatic updates are off." } },
    { plan: undefined, planFailed: true },
  ]) {
    const view = describe({ ...base, ...patch });
    expect(view.tone).toBe("off");
    expect(view.allCurrent).toBe(false);
    expect(view.rows.map((row) => row.text).join(" ")).not.toMatch(/all .*up to date/);
  }
  expect(texts({ plan: { ...plan, plugins_checked: false } })).toContain("Couldn't check plugin updates right now");
});

it("does not call a stale check current", () => {
  const view = describe({ ...base, status: { ...status, last_ok_at: at("06:00") } });
  expect(view.tone).toBe("off");
  expect(view.rows[0]?.text).toBe("Couldn't check for updates right now");
  expect(view.rows[0]?.detail).toBe("Last successful check: 06:00");
  expect(view.canRetry).toBe(true);
});

it("says a failed check could not run, with the last good one, and offers a retry", () => {
  const view = describe({ ...base, status: { ...status, check_failed: true, checked_at: at("10:39") } });
  expect(view.rows[0]).toMatchObject({
    text: "Couldn't check for updates right now",
    detail: "Last successful check: 10:32",
    tone: "off",
  });
  expect(view.canRetry).toBe(true);
  expect(JSON.stringify(view)).not.toMatch(/unavailable/i);
});

it("shows why a check or an update failed instead of saying nothing", () => {
  const core = describe({
    ...base,
    status: { ...status, check_failed: true },
    plan: { ...plan, core_checked: false, error: "hz: rate-limited" },
  });
  expect(core.rows[0]?.detail).toContain("hz: rate-limited");
  const plugins = describe({ ...base, plan: { ...plan, plugins_checked: false, error: "plugins: offline" } });
  expect(plugins.rows.find((row) => row.id === "plugins")?.detail).toBe("plugins: offline");
  expect(plugins.tone).not.toBe("ok");
});

it("gives the release source's own reason when the last check could not ask", () => {
  const view = describe({
    ...base,
    status: { ...status, check_failed: true, check_error: "ConnectError: no route to host" },
  });
  expect(view.rows[0]).toMatchObject({ text: "Couldn't check for updates right now" });
  expect(view.rows[0]?.detail).toMatch(/^ConnectError: no route to host Last successful check: /);
});

it("says there has been no successful check yet, and checks while the first answer is awaited", () => {
  const never = describe({ ...base, status: { ...status, last_ok_at: null, check_failed: true } });
  expect(never.rows[0]).toMatchObject({
    text: "Couldn't check for updates right now",
    detail: "No successful check yet.",
  });
  const first = describe({ ...base, status: { ...status, last_ok_at: null, checked_at: null } });
  expect(first.rows[0]).toMatchObject({ text: "Checking for updates…", busy: true });
  expect(describe({ ...base, status: undefined }).rows[0]?.text).toBe("Checking for updates…");
});

it("gives Heinzel and each plugin its own line when they differ", () => {
  const view = describe({
    ...base,
    status: { ...status, latest: "0.9.28", available: true },
    plan: {
      ...plan,
      plugins: { "heinzel-weather": "0.9.3" },
      holds: [
        { name: "heinzel-google", why: "pinned", version: "0.9.1" },
        { name: "heinzel-acme", why: "source", how: "git" },
      ],
    },
  });
  expect(view.rows.map((row) => row.text)).toEqual([
    "Heinzelmännchen 0.9.28 is available",
    "heinzel-weather 0.9.3 is available",
    "heinzel-google is pinned to 0.9.1; updates skip it",
    "heinzel-acme from git isn't updated by Heinzelmännchen",
  ]);
  expect(view.count).toBe(2);
  expect(view.tone).toBe("warn");
});

it("says a plugin kept at its installed version by choice, and offers to let it update again", () => {
  const view = describe({ ...base, plan: { ...plan, holds: [{ name: "heinzel-example", why: "kept" }] } });
  const row = view.rows.find((found) => found.id.startsWith("hold"));
  expect(row?.text).toBe("heinzel-example stays at its installed version by your choice");
  expect(row?.keep).toBe("heinzel-example");
});

it("groups plugins Heinzel doesn't update by source into one line with the one command", () => {
  const view = describe({
    ...base,
    plan: {
      ...plan,
      holds: [
        { name: "heinzel-a", why: "source", how: "git" },
        { name: "heinzel-b", why: "source", how: "git" },
        { name: "heinzel-c", why: "source", how: "git" },
        { name: "heinzel-d", why: "source", how: "git" },
        { name: "heinzel-e", why: "source", how: "folder" },
      ],
    },
  });
  const held = view.rows.filter((row) => row.id.startsWith("hold"));
  expect(held).toEqual([
    {
      id: "hold:git",
      tone: "off",
      text: "4 plugins from git update only by hand",
      detail: "heinzel-a, heinzel-b, heinzel-c, heinzel-d. To update one, add it again under Plugins.",
      unpin: undefined,
    },
    {
      id: "hold:heinzel-e",
      tone: "off",
      text: "heinzel-e from a folder isn't updated by Heinzelmännchen",
      detail: undefined,
      unpin: undefined,
    },
  ]);
  for (const row of held) expect(row.text.length).toBeLessThanOrEqual(60);
});

it("keeps core current and a held plugin from showing green", () => {
  const view = describe({
    ...base,
    plan: { ...plan, holds: [{ name: "heinzel-google", why: "pinned", version: "0.9.1" }] },
  });
  expect(view.tone).toBe("off");
  expect(view.rows[0]?.tone).toBe("ok");
  expect(view.rows.map((row) => row.text)).toContain("heinzel-google is pinned to 0.9.1; updates skip it");
});

it("describes folders and links, progress, and a failed update with its reason", () => {
  expect(
    texts({
      plan: {
        ...plan,
        holds: [
          { name: "a", why: "source", how: "folder" },
          { name: "b", why: "source", how: "link" },
        ],
      },
    }),
  ).toEqual(
    expect.arrayContaining([
      "a from a folder isn't updated by Heinzelmännchen",
      "b from a link isn't updated by Heinzelmännchen",
    ]),
  );
  expect(describe({ ...base, phase: "Installing" }).rows[0]).toMatchObject({ text: "Installing", busy: true });
  expect(describe({ ...base, plan: { ...plan, phase: "applying" } }).rows[0]?.text).toBe("Updating Heinzelmännchen…");
  const failed = describe({ ...base, problem: "Installer failed." });
  expect(failed.tone).toBe("bad");
  expect(failed.rows[0]).toMatchObject({ text: "Installer failed.", alert: true });
});

it("says a newer release waits for its acceptance, and only while it is held", () => {
  const view = describe({
    ...base,
    status: { ...status, latest: "0.9.31", available: true },
    plan: { ...plan, core_held: "0.9.31" },
  });
  expect(view.rows.map((row) => [row.id, row.tone, row.text])).toEqual([
    ["core", "warn", "Heinzelmännchen 0.9.31 is available"],
    ["core-held", "off", "Heinzelmännchen 0.9.31 is held back; update by hand"],
  ]);
  expect(texts({ plan: { ...plan, core_held: null } })).toEqual(["Heinzelmännchen 0.9.27 is up to date · 10:32"]);
  expect(
    texts({ plan: { ...plan, phase: "off", reason: "Automatic updates are off.", core_held: "0.9.31" } }),
  ).not.toContain("Heinzelmännchen 0.9.31 is held back; update by hand");
});

it("keeps telling the last failed update after its message was read, until one works", () => {
  const failure = { at: at("09:15"), reason: "uv failed: a file exited 2" };
  const view = describe({ ...base, plan: { ...plan, last_failure: failure } });
  expect(view.rows.find((row) => row.id === "last-failure")).toMatchObject({
    tone: "off",
    text: "Last automatic update failed · 09:15",
    detail: "uv failed: a file exited 2",
    logs: true,
  });
  expect(
    texts({ plan: { ...plan, last_failure: failure, message: "The automatic update didn't work." } }),
  ).not.toContain("Last automatic update failed · 09:15");
  expect(texts({ plan: { ...plan, last_failure: null } })).toEqual(["Heinzelmännchen 0.9.27 is up to date · 10:32"]);
});

it("tells a failed update once, not again as the plan's message", () => {
  const error = "uv is required to manage Heinzelmännchen's installation; it is not in /usr/bin, /bin.";
  const shown = texts({ plan: { ...plan, message: error }, problem: error });
  expect(shown.filter((text) => text === error)).toHaveLength(1);
  expect(texts({ message: error, problem: error }).filter((text) => text === error)).toHaveLength(1);
});

it("says when plugins were last checked, under the core line", () => {
  const view = describe({ ...base, plan: { ...plan, checked_at: at("10:35") } });
  expect(view.rows[0]?.detail).toBe("Plugins checked 10:35");
  expect(describe({ ...base, plan: { ...plan, plugins_checked: false } }).rows[0]?.detail).toBeUndefined();
});
