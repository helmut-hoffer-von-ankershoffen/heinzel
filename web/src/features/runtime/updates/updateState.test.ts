import { expect, it } from "vitest";
import type { AutoUpdateStatus } from "./autoUpdateApi";
import type { UpdateStatus } from "./controller";
import { describe, type Inputs, type Kind } from "./updateState";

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

const said = (input: Partial<Inputs>) => {
  const view = describe({ ...base, ...input });
  return [view.headline, ...view.rows.flatMap((row) => [row.text, ...(row.detail ? [row.detail] : [])])];
};
const newer = { ...status, latest: "0.9.29", available: true };

// Every state the pane can be in: its one headline, and who acts next.
const STATES: [Kind, Partial<Inputs>, string, string[]][] = [
  ["current", {}, "Everything is up to date · 0.9.27", []],
  [
    "core-current",
    { plan: { ...plan, holds: [{ name: "heinzel-google", why: "pinned", version: "0.9.1" }] } },
    "Heinzelmännchen 0.9.27 is up to date",
    ["heinzel-google is pinned to 0.9.1; updates skip it"],
  ],
  [
    "waiting",
    { status: newer, plan: { ...plan, core_held: "0.9.29" } },
    "You have 0.9.27 · 0.9.29 is on its way",
    ["0.9.29 waits for its safety checks", "It installs by itself once it passes. Nothing to do."],
  ],
  [
    "ready",
    { status: newer, plan: { ...plan, phase: "countdown", core: "0.9.29", apply_at: at("10:45"), seconds_left: 300 } },
    "Update ready: 0.9.29 installs at 10:45",
    ["Nothing to do: it installs by itself."],
  ],
  [
    "ready",
    { status: newer, plan: { ...plan, phase: "waiting", core: "0.9.29", next_window_at: at("12:00") } },
    "Update ready: 0.9.29 installs after 12:00",
    ["Nothing to do: it installs by itself."],
  ],
  [
    "ready",
    { status: newer, plan: { ...plan, phase: "waiting", core: "0.9.29", plugins: { "heinzel-sm": "0.4.5" } } },
    "0.9.29 and 1 plugin update install soon",
    ["Nothing to do: it installs by itself.", "heinzel-sm 0.4.5 is ready"],
  ],
  [
    "ready",
    { plan: { ...plan, phase: "waiting", plugins: { "heinzel-sm": "0.4.5" }, next_window_at: at("11:00") } },
    "1 plugin update installs after 11:00",
    ["Nothing to do: it installs by itself.", "heinzel-sm 0.4.5 is ready"],
  ],
  [
    "ready",
    { plan: { ...plan, phase: "waiting", plugins: { "heinzel-sm": "0.4.5", "heinzel-hm": "0.3.46" } } },
    "2 plugin updates install soon",
    ["Nothing to do: it installs by itself.", "heinzel-sm 0.4.5 is ready", "heinzel-hm 0.3.46 is ready"],
  ],
  [
    "manual",
    { status: newer, plan: { ...plan, enabled: false, phase: "off", reason: "Automatic updates are off." } },
    "0.9.29 is available · automatic updates are off",
    ["Nothing installs by itself: you update here.", "Plugin updates aren't being checked"],
  ],
  [
    "manual",
    { status: newer, edge: true },
    "0.9.29 is available · you update on edge",
    ["Nothing installs by itself: you update here."],
  ],
  [
    "auto-failed",
    {
      status: newer,
      plan: {
        ...plan,
        phase: "waiting",
        core: "0.9.29",
        next_window_at: at("15:15"),
        last_failure: { at: at("09:15"), reason: "uv failed: a file exited 2" },
      },
    },
    "Automatic update failed · 09:15",
    ["uv failed: a file exited 2", "It tries again by itself after 15:15."],
  ],
  [
    "manual",
    { status: newer, plan: undefined, planFailed: true },
    "Heinzelmännchen 0.9.29 is available",
    ["Couldn't check plugin updates right now"],
  ],
  ["manual", { status: newer, plan: { ...plan, core_checked: null } }, "Heinzelmännchen 0.9.29 is available", []],
  [
    "manual",
    { status: newer, plan: { ...plan, enabled: false, phase: "off", held: "hz runs from a source checkout." } },
    "Heinzelmännchen 0.9.29 is available",
    [],
  ],
  ["failed", { problem: "Installer failed." }, "Update failed", ["Installer failed."]],
  ["updating", { phase: "Installing" }, "Updating Heinzelmännchen…", ["Installing"]],
  ["updating", { plan: { ...plan, phase: "applying" } }, "Updating Heinzelmännchen…", []],
  ["restart", { status: { ...status, installed: "0.9.28" } }, "0.9.28 is installed · restart to load it", []],
  [
    "unknown",
    { status: { ...status, check_failed: true, check_error: "ConnectError: no route to host" } },
    "Couldn't check for updates right now",
    ["ConnectError: no route to host", "Last successful check: 10:32"],
  ],
  ["checking", { status: undefined }, "Checking for updates…", []],
  [
    "off",
    { plan: { ...plan, enabled: false, phase: "off", held: "hz runs from a source checkout." } },
    "Updates are off here",
    [],
  ],
  [
    "desktop",
    { status: { ...status, desktop: { version: "0.9.20", variant: "native", behind: true } } },
    "Desktop app 0.9.20 is older than 0.9.27",
    [],
  ],
];

it.each(STATES)("says the %s state in one headline, then who acts next (%#)", (kind, input, headline, rows) => {
  const view = describe({ ...base, ...input });
  expect(view.kind).toBe(kind);
  expect(said(input)).toEqual([headline, ...rows]);
});

it("covers every state the pane has", () => {
  const kinds: Kind[] = [
    "updating",
    "failed",
    "restart",
    "auto-failed",
    "ready",
    "manual",
    "waiting",
    "current",
    "core-current",
    "desktop",
    "unknown",
    "checking",
    "off",
  ];
  expect([...new Set(STATES.map(([kind]) => kind))].sort()).toEqual([...kinds].sort());
});

it("keeps every headline within the pane's 60 characters", () => {
  for (const [, input] of STATES) expect(describe({ ...base, ...input }).headline.length).toBeLessThanOrEqual(60);
});

it("never says up to date and something newer at once (the owner's Mac, bead c6dbr)", () => {
  // 0.9.92 runs; 0.9.94 is published without its verdict; 0.9.93 was published, never accepted, and is replaced.
  const view = describe({
    ...base,
    status: { ...status, current: "0.9.92", latest: "0.9.94", available: true },
    plan: {
      ...plan,
      version: "0.9.92",
      core_held: "0.9.93",
      message: "hz is up to date: 0.9.92, updated automatically.",
    },
  });
  const all = JSON.stringify(view);
  expect(view.kind).toBe("waiting");
  expect(view.headline).toBe("You have 0.9.92 · 0.9.94 is on its way");
  expect(all).not.toContain("0.9.93");
  expect(all).not.toMatch(/up to date|by hand|held back|Updates available/);
  expect(view.tone).toBe("off");
  expect(view.available).toBe(false);
  expect(view.facts).toEqual([
    "Installed: Heinzelmännchen 0.9.92",
    "Newest release: 0.9.94 · in its safety checks",
    "Heinzelmännchen checked: 10:32",
    "Plugins checked: 10:32",
    "It checks by itself about every 30 minutes.",
  ]);
});

it("names a release that waits behind the one that installs, and never one a newer release replaced", () => {
  const view = describe({
    ...base,
    status: { ...status, latest: "0.9.30", available: true },
    plan: { ...plan, phase: "waiting", core: "0.9.28", core_held: "0.9.29" },
  });
  expect(view.kind).toBe("ready");
  expect(view.headline).toBe("Update ready: 0.9.28 installs soon");
  expect(view.rows.map((row) => row.text)).toContain("0.9.30 waits for its safety checks");
  expect(JSON.stringify(view)).not.toContain("0.9.29");
});

it("still names a newer Heinzel nothing is known about while plugins install by themselves", () => {
  const view = describe({
    ...base,
    status: newer,
    plan: { ...plan, core_checked: null, phase: "waiting", plugins: { "heinzel-sm": "0.4.5" } },
  });
  expect(view.kind).toBe("ready");
  expect(view.rows.map((row) => row.text)).toEqual([
    "Nothing to do: it installs by itself.",
    "Heinzelmännchen 0.9.29 is available",
    "heinzel-sm 0.4.5 is ready",
  ]);
});

it("says one last-checked time and what it covers: the older one when both answered", () => {
  expect(describe(base).lastChecked).toBe("Last checked 10:32 · Heinzelmännchen and plugins");
  const later = describe({ ...base, plan: { ...plan, checked_at: at("10:35") } });
  expect(later.lastChecked).toBe("Last checked 10:32 · Heinzelmännchen and plugins");
  expect(later.facts).toEqual(expect.arrayContaining(["Heinzelmännchen checked: 10:32", "Plugins checked: 10:35"]));
  const earlier = describe({ ...base, plan: { ...plan, checked_at: at("10:10") } });
  expect(earlier.lastChecked).toBe("Last checked 10:10 · Heinzelmännchen and plugins");
  expect(describe({ ...base, plan: { ...plan, plugins_checked: false } }).lastChecked).toBe(
    "Last checked 10:32 · Heinzelmännchen only",
  );
  expect(describe({ ...base, status: { ...status, last_ok_at: null } }).lastChecked).toBe(
    "Last checked 10:32 · plugins only",
  );
  expect(describe({ ...base, status: undefined, plan: undefined }).lastChecked).toBeNull();
});

it("tells the facts for the details, with each plugin release that waits in the server's words", () => {
  const view = describe({
    ...base,
    status: newer,
    plan: { ...plan, phase: "waiting", core: "0.9.29", plugins_held: ["heinzel-sm 0.4.5 waits: it is too new."] },
  });
  expect(view.facts).toEqual([
    "Installed: Heinzelmännchen 0.9.27",
    "Newest release: 0.9.29 · installs by itself",
    "Heinzelmännchen checked: 10:32",
    "Plugins checked: 10:32",
    "heinzel-sm 0.4.5 waits: it is too new.",
    "It checks by itself about every 30 minutes.",
  ]);
  expect(describe(base).facts[1]).toBe("Newest release: 0.9.27 · installed");
  expect(describe({ ...base, status: { ...status, latest: null } }).facts[1]).toBe("Newest release: unknown");
  const off = describe({ ...base, status: newer, plan: { ...plan, enabled: false, phase: "off" } });
  expect(off.facts).toEqual([
    "Installed: Heinzelmännchen 0.9.27",
    "Newest release: 0.9.29",
    "Heinzelmännchen checked: 10:32",
    "Plugins checked: 10:32",
  ]);
});

it("is green only when a fresh check confirmed Heinzel and the plugins", () => {
  const view = describe(base);
  expect(view.tone).toBe("ok");
  expect(view.allCurrent).toBe(true);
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
    expect(view.kind).toBe("core-current");
    expect(view.headline).toBe("Heinzelmännchen 0.9.27 is up to date");
  }
  expect(said({ plan: { ...plan, plugins_checked: false } })).toContain("Couldn't check plugin updates right now");
});

it("does not call a stale check current", () => {
  const view = describe({ ...base, status: { ...status, last_ok_at: at("06:00") } });
  expect(view.tone).toBe("off");
  expect(view.headline).toBe("Couldn't check for updates right now");
  expect(view.rows[0]?.text).toBe("Last successful check: 06:00");
  expect(view.canRetry).toBe(true);
});

it("says a failed check could not run, with the last good one, and offers a retry", () => {
  const view = describe({ ...base, status: { ...status, check_failed: true, checked_at: at("10:39") } });
  expect(view.headline).toBe("Couldn't check for updates right now");
  expect(view.rows[0]).toMatchObject({ text: "Last successful check: 10:32", tone: "off" });
  expect(view.canRetry).toBe(true);
  expect(JSON.stringify(view)).not.toMatch(/unavailable/i);
});

it("shows why a check or an update failed instead of saying nothing", () => {
  const core = describe({
    ...base,
    status: { ...status, check_failed: true },
    plan: { ...plan, core_checked: false, error: "hz: rate-limited" },
  });
  expect(core.rows[0]).toMatchObject({ text: "hz: rate-limited", detail: "Last successful check: 10:32" });
  const plugins = describe({ ...base, plan: { ...plan, plugins_checked: false, error: "plugins: offline" } });
  expect(plugins.rows.find((row) => row.id === "plugins")?.detail).toBe("plugins: offline");
  expect(plugins.tone).not.toBe("ok");
});

it("says there has been no successful check yet, and checks while the first answer is awaited", () => {
  const never = describe({ ...base, status: { ...status, last_ok_at: null, check_failed: true } });
  expect(never.headline).toBe("Couldn't check for updates right now");
  expect(never.rows[0]?.text).toBe("No successful check yet.");
  const first = describe({ ...base, status: { ...status, last_ok_at: null, checked_at: null } });
  expect(first.kind).toBe("checking");
  expect(describe({ ...base, status: undefined }).headline).toBe("Checking for updates…");
});

it("counts what installs, for the icon: Heinzel and each plugin", () => {
  const view = describe({
    ...base,
    status: newer,
    plan: {
      ...plan,
      phase: "waiting",
      core: "0.9.29",
      plugins: { "heinzel-weather": "0.9.3" },
      holds: [
        { name: "heinzel-google", why: "pinned", version: "0.9.1" },
        { name: "heinzel-acme", why: "source", how: "git" },
      ],
    },
  });
  expect(view.rows.map((row) => row.text)).toEqual([
    "Nothing to do: it installs by itself.",
    "heinzel-weather 0.9.3 is ready",
    "heinzel-google is pinned to 0.9.1; updates skip it",
    "heinzel-acme from git: you update it yourself",
  ]);
  expect(view.count).toBe(2);
  expect(view.tone).toBe("warn");
  expect(view.available).toBe(true);
  expect(view.parts).toEqual([
    { id: "core", label: "Heinzelmännchen" },
    { id: "plugin:heinzel-weather", label: "heinzel-weather" },
  ]);
});

it("says a plugin kept at its installed version by choice, and offers to let it update again", () => {
  const view = describe({ ...base, plan: { ...plan, holds: [{ name: "heinzel-example", why: "kept" }] } });
  const row = view.rows.find((found) => found.id.startsWith("hold"));
  expect(row?.text).toBe("heinzel-example stays at its installed version by your choice");
  expect(row?.keep).toBe("heinzel-example");
});

it("gives each plugin from git, a folder or a link its own line with an Update action", () => {
  const view = describe({
    ...base,
    plan: {
      ...plan,
      holds: [
        { name: "heinzel-a", why: "source", how: "git" },
        { name: "heinzel-e", why: "source", how: "folder" },
        { name: "heinzel-l", why: "source", how: "link" },
      ],
    },
  });
  const held = view.rows.filter((row) => row.id.startsWith("hold"));
  expect(held.map((row) => [row.id, row.text, row.refresh])).toEqual([
    ["hold:heinzel-a", "heinzel-a from git: you update it yourself", "heinzel-a"],
    ["hold:heinzel-e", "heinzel-e from a folder: you update it yourself", "heinzel-e"],
    ["hold:heinzel-l", "heinzel-l from a link: you update it yourself", "heinzel-l"],
  ]);
  for (const row of held) expect(row.text.length).toBeLessThanOrEqual(60);
  expect(view.tone).toBe("off");
});

it("keeps telling the last failed update after its message was read, until one works", () => {
  const failure = { at: at("09:15"), reason: "uv failed: a file exited 2" };
  const view = describe({ ...base, plan: { ...plan, last_failure: failure } });
  expect(view.headline).toBe("Automatic update failed · 09:15");
  expect(view.rows.find((row) => row.id === "last-failure")).toMatchObject({
    tone: "off",
    text: "uv failed: a file exited 2",
    logs: true,
  });
  const told = describe({
    ...base,
    plan: { ...plan, last_failure: failure, message: "The automatic update didn't work." },
  });
  expect(told.headline).toBe("Automatic update failed · 09:15");
  expect(told.rows.map((row) => row.id)).toEqual(["message"]);
  expect(describe({ ...base, plan: { ...plan, last_failure: null } }).kind).toBe("current");
});

it("tells a failed update once, not again as the plan's message", () => {
  const error = "uv is required to manage Heinzelmännchen's installation; it is not in /usr/bin, /bin.";
  const shown = said({ plan: { ...plan, message: error }, problem: error });
  expect(shown.filter((text) => text === error)).toHaveLength(1);
  expect(said({ message: error, problem: error }).filter((text) => text === error)).toHaveLength(1);
});

it("says how a check the person asked for ended, first", () => {
  expect(describe({ ...base, checked: "done" }).rows[0]?.text).toBe("Checked a moment ago.");
  expect(describe({ ...base, checked: "partial" }).rows[0]?.text).toBe(
    "Checked a moment ago, but not everything answered.",
  );
  expect(describe({ ...base, checked: "skipped" }).rows[0]?.text).toBe(
    "Not checked again. The last check was at 10:32.",
  );
  expect(describe({ ...base, plan: { ...plan, checked_at: null }, checked: "skipped" }).rows[0]?.text).toBe(
    "No check ran.",
  );
});
