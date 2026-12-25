import { expect, it } from "vitest";
import type { AutoUpdateStatus } from "./autoUpdateApi";
import type { UpdateStatus } from "./controller";
import { describe, type Inputs, type Kind, whenText } from "./updateState";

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
const hoursAgo = (hours: number) => new Date(now.getTime() - hours * 3_600_000).toISOString();
const base: Inputs = {
  status,
  statusFailed: false,
  plan,
  planFailed: false,
  now,
  phase: null,
  message: null,
  problem: null,
  minAgeHours: 6,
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
    "You have 0.9.27 · 0.9.29 is waiting",
    [
      "Automatic updates don't install 0.9.29 yet",
      "Its safety checks have no result yet. Nothing to do; a newer release may replace it.",
    ],
  ],
  [
    // The server skipped the newest release without asking for its verdict: it is inside its waiting time.
    "waiting",
    { status: newer, plan: { ...plan, core_held: "0.9.28" } },
    "You have 0.9.27 · 0.9.29 is waiting",
    ["Automatic updates don't install 0.9.29 yet", "It is under 6 hours old; they wait that long. Nothing to do."],
  ],
  [
    "waiting",
    { status: newer, minAgeHours: null },
    "You have 0.9.27 · 0.9.29 is waiting",
    ["Automatic updates don't install 0.9.29 yet", "It is too new; they wait some hours first. Nothing to do."],
  ],
  [
    // The release appeared after the server's last look: no reason is claimed.
    "waiting",
    { status: { ...newer, last_ok_at: at("10:38") } },
    "You have 0.9.27 · 0.9.29 is waiting",
    ["Automatic updates don't install 0.9.29 yet", "They have not looked at it yet. Nothing to do."],
  ],
  [
    // A release that failed and was put back does not install by itself: no "nothing to do".
    "waiting",
    { status: newer, plan: { ...plan, last_failure: { at: hoursAgo(30), reason: "uv failed: a file exited 2" } } },
    "You have 0.9.27 · 0.9.29 is waiting",
    [
      "An automatic update failed earlier · Nov 6, 04:40",
      "uv failed: a file exited 2",
      "Automatic updates don't install 0.9.29 yet",
      "The last automatic update failed and was put back. Install it here, or wait for a newer release.",
    ],
  ],
  [
    "ready",
    { status: newer, plan: { ...plan, phase: "countdown", core: "0.9.29", apply_at: at("10:45"), seconds_left: 300 } },
    "0.9.29 installs by itself at 10:45",
    ["Nothing to do: this happens by itself."],
  ],
  [
    "ready",
    { status: newer, plan: { ...plan, phase: "waiting", core: "0.9.29", next_window_at: at("12:00") } },
    "0.9.29 installs by itself after 12:00",
    ["Nothing to do: this happens by itself."],
  ],
  [
    "ready",
    { status: newer, plan: { ...plan, phase: "waiting", core: "0.9.29", plugins: { "heinzel-sm": "0.4.5" } } },
    "0.9.29 and 1 plugin update install soon",
    ["Nothing to do: this happens by itself.", "heinzel-sm 0.4.5 installs by itself"],
  ],
  [
    "ready",
    { plan: { ...plan, phase: "waiting", plugins: { "heinzel-sm": "0.4.5" }, next_window_at: at("11:00") } },
    "1 plugin update installs after 11:00",
    ["Nothing to do: this happens by itself.", "heinzel-sm 0.4.5 installs by itself"],
  ],
  [
    "ready",
    { plan: { ...plan, phase: "waiting", plugins: { "heinzel-sm": "0.4.5", "heinzel-hm": "0.3.46" } } },
    "2 plugin updates install soon",
    [
      "Nothing to do: this happens by itself.",
      "heinzel-sm 0.4.5 installs by itself",
      "heinzel-hm 0.3.46 installs by itself",
    ],
  ],
  [
    "manual",
    { status: newer, plan: { ...plan, enabled: false, phase: "off", reason: "Automatic updates are off." } },
    "0.9.29 is available · install it here",
    ["Automatic updates are off, so nothing installs by itself.", "Plugins are checked when this pane opens"],
  ],
  [
    // Off for another reason than the switch: the reason is told, never "automatic updates are off".
    "manual",
    {
      status: newer,
      plan: {
        ...plan,
        enabled: false,
        phase: "off",
        reason: "This server can't restart itself, so it can't update itself.",
      },
    },
    "Heinzelmännchen 0.9.29 is available",
    ["This server can't restart itself, so it can't update itself.", "Plugins are checked when this pane opens"],
  ],
  [
    // An installation this pane can't update is never told to install here.
    "manual",
    {
      status: { ...newer, supported: false },
      plan: { ...plan, enabled: false, phase: "off", reason: "Automatic updates are off." },
    },
    "Heinzelmännchen 0.9.29 is available",
    ["Automatic updates are off, so nothing installs by itself.", "Plugin updates aren't being checked"],
  ],
  [
    // Off, with a release the server once held back: no claim about safety checks nobody asks for.
    "manual",
    { status: newer, plan: { ...plan, enabled: false, phase: "off", core_held: "0.9.29" } },
    "Heinzelmännchen 0.9.29 is available",
    ["Plugins are checked when this pane opens"],
  ],
  [
    // On Dev automatic updates install an accepted release candidate; one they hold back is named with the server's
    // own reason.
    "waiting",
    {
      status: newer,
      channel: "dev",
      plan: {
        ...plan,
        core_held: "0.9.29",
        core_held_reason: "Release candidate 0.9.29 waits: it has not passed its acceptance tests yet.",
      },
    },
    "You have 0.9.27 · 0.9.29 is waiting",
    [
      "Automatic updates don't install 0.9.29 yet",
      "Release candidate 0.9.29 waits: it has not passed its acceptance tests yet.",
    ],
  ],
  [
    // On Dev without the server's words no reason is guessed (never "too young").
    "waiting",
    { status: newer, channel: "dev" },
    "You have 0.9.27 · 0.9.29 is waiting",
    ["Automatic updates don't install 0.9.29 yet", "They have not said why yet. Nothing to do."],
  ],
  [
    // On main a click installs that branch's newest build: the stable version is not named.
    "manual",
    { status: newer, channel: "main" },
    "A newer build is available · install it here",
    ["You get early builds: Heinzelmännchen itself waits for you."],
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
    "Automatic update to 0.9.29 failed · 09:15",
    ["uv failed: a file exited 2", "It tries again by itself after 15:15."],
  ],
  [
    // The six-hour hold is over: the same release installs again by itself, the failure is a past event.
    "ready",
    {
      status: newer,
      plan: {
        ...plan,
        phase: "waiting",
        core: "0.9.29",
        next_window_at: at("09:00"),
        last_failure: { at: hoursAgo(8), reason: "uv failed: a file exited 2" },
      },
    },
    "0.9.29 installs by itself soon",
    [
      "An automatic update failed earlier · 02:40",
      "uv failed: a file exited 2",
      "Nothing to do: this happens by itself.",
    ],
  ],
  [
    // Something blocks what waits: no install time is promised, and the server's reason is the next line.
    "blocked",
    {
      status: newer,
      plan: {
        ...plan,
        phase: "waiting",
        core: "0.9.29",
        next_window_at: at("12:00"),
        message: "heinzel-acme 0.2.0 doesn't allow hz 0.9.29, so the update waits.",
      },
    },
    "0.9.29 is not installing yet",
    ["heinzel-acme 0.2.0 doesn't allow hz 0.9.29, so the update waits."],
  ],
  [
    // Offline with an update found earlier: the failed check leads, and no install time is promised.
    "unknown",
    {
      status: { ...newer, check_failed: true, check_error: "GitHub could not be reached." },
      plan: { ...plan, phase: "waiting", core: "0.9.29", next_window_at: at("12:00") },
    },
    "Couldn't check for updates right now",
    [
      "GitHub could not be reached.",
      "It tries again by itself, or use Check for updates.",
      "0.9.29 was found earlier",
      "It installs by itself later; no time is known now.",
    ],
  ],
  ["changed", { changed: true }, "Nothing was installed", ["What would be installed changed. Review it, then update."]],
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
  ["restart", { status: { ...status, installed: "0.9.28" } }, "0.9.28 is installed · starts after a restart", []],
  [
    "unknown",
    { status: { ...status, check_failed: true, check_error: "ConnectError: no route to host" } },
    "Couldn't check for updates right now",
    ["ConnectError: no route to host", "It tries again by itself, or use Check for updates."],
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
    "changed",
    "auto-failed",
    "blocked",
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

it("never promises an install, or says nothing is to do, while something blocks or failed", () => {
  for (const [kind, input] of STATES) {
    if (kind !== "blocked" && kind !== "auto-failed") continue;
    expect(said(input).join(" ")).not.toMatch(/Nothing to do|installs by itself|soon/);
  }
  // A put-back release, and a check that fails: no install time either.
  const putBack = said({ status: newer, plan: { ...plan, last_failure: { at: hoursAgo(30), reason: "it failed" } } });
  expect(putBack.join(" ")).not.toMatch(/Nothing to do|installs by itself/);
});

it("offers the click as an option only while automatic updates really bring the release", () => {
  const auto = (input: Partial<Inputs>) => describe({ ...base, ...input }).automatic;
  expect(auto({ status: newer })).toBe(true);
  expect(auto({ status: newer, plan: { ...plan, phase: "waiting", core: "0.9.29" } })).toBe(true);
  // A release that failed and was put back does not come by itself, and switched off nothing does.
  expect(auto({ status: newer, plan: { ...plan, last_failure: { at: hoursAgo(30), reason: "it failed" } } })).toBe(
    false,
  );
  expect(auto({ status: newer, plan: { ...plan, enabled: false, phase: "off" } })).toBe(false);
  expect(auto({})).toBe(false);
});

it("says in the details that a release installs by itself only while that is what happens next", () => {
  const waits = { ...plan, phase: "waiting" as const, core: "0.9.29", next_window_at: at("12:00") };
  expect(describe({ ...base, status: newer, plan: waits }).facts[1]).toBe("Newest: 0.9.29 · installs by itself");
  const blocked = describe({ ...base, status: newer, plan: { ...waits, message: "heinzel-acme blocks it." } });
  expect(blocked.kind).toBe("blocked");
  expect(blocked.facts[1]).toBe("Newest: 0.9.29");
});

it("claims safety checks only where the server asked for their result", () => {
  for (const [, input] of STATES) {
    const view = describe({ ...base, ...input });
    const held = input.plan?.core_held;
    const asked = input.plan?.phase !== "off" && held !== undefined && held === input.status?.latest;
    if (!asked) expect(JSON.stringify(view)).not.toMatch(/safety/i);
  }
});

it("stays blocked after the server's message was read away, and falls back to the message on an older server", () => {
  const waits = { ...plan, phase: "waiting" as const, core: "0.9.29", next_window_at: at("09:00") };
  const why = "heinzel-acme 0.2.0 doesn't allow hz 0.9.29, so the update waits.";
  // The message was dismissed (OK on the notice): the server still blocks, so nothing is promised.
  const dismissed = describe({ ...base, status: newer, plan: { ...waits, blocked: why, message: null } });
  expect(dismissed.kind).toBe("blocked");
  expect(dismissed.headline).toBe("0.9.29 is not installing yet");
  expect(dismissed.automatic).toBe(false);
  expect(dismissed.rows.map((row) => row.text)).toEqual([why]);
  expect(JSON.stringify(dismissed)).not.toMatch(/Nothing to do|installs by itself|soon/);
  // Said once while the message is still there.
  const told = describe({ ...base, status: newer, plan: { ...waits, blocked: why, message: why } });
  expect(told.rows.map((row) => row.text)).toEqual([why]);
  // A server that sends the field and blocks nothing: its message alone blocks nothing.
  const free = describe({ ...base, status: newer, plan: { ...waits, blocked: null, message: "A note." } });
  expect(free.kind).toBe("ready");
  // An older server sends no such field: its message while the plan waits is the sign, as before.
  expect(describe({ ...base, status: newer, plan: { ...waits, message: why } }).kind).toBe("blocked");
  expect(describe({ ...base, status: newer, plan: waits }).kind).toBe("ready");
});

it("shows the running step with a spinner", () => {
  expect(describe({ ...base, phase: "Installing" }).rows[0]).toMatchObject({ id: "applying", busy: true });
});

it("marks a failed update as an alert in red", () => {
  const view = describe({ ...base, problem: "Installer failed." });
  expect(view.rows.find((row) => row.id === "problem")).toMatchObject({ alert: true, tone: "bad" });
  expect(view.tone).toBe("bad");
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
  expect(view.headline).toBe("You have 0.9.92 · 0.9.94 is waiting");
  expect(all).not.toContain("0.9.93");
  // 0.9.93 is the release whose verdict the server asked for: 0.9.94 was skipped as too new, so nothing is claimed
  // about its safety checks.
  expect(all).not.toMatch(/up to date|by hand|held back|Updates available|safety|on its way/);
  expect(view.waitingWhy).toBe("It is under 6 hours old; they wait that long. Nothing to do.");
  expect(view.tone).toBe("off");
  expect(view.available).toBe(false);
  expect(view.facts).toEqual([
    "Installed: 0.9.92",
    "Newest: 0.9.94 · does not install by itself yet",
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
  expect(view.headline).toBe("0.9.28 installs by itself soon");
  expect(view.rows.map((row) => row.text)).toContain("0.9.30 is newer; it does not install by itself yet");
  // The pane tells the button's line which release installs by itself, so it can say that a click takes another.
  expect(view.ready).toBe("0.9.28");
  expect(view.automatic).toBe(true);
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
    "Nothing to do: this happens by itself.",
    "Heinzelmännchen 0.9.29 is available",
    "heinzel-sm 0.4.5 installs by itself",
  ]);
});

it("says one last-checked time and what it covers: the older one when both answered", () => {
  expect(describe(base).lastChecked).toBe("Last checked 10:32 · Heinzelmännchen and plugins");
  const later = describe({ ...base, plan: { ...plan, checked_at: at("10:35") } });
  expect(later.lastChecked).toBe("Last checked 10:32 · Heinzelmännchen and plugins");
  // Two times a few minutes apart are one check for a reader; far apart, the details tell them apart.
  expect(later.facts.join(" ")).not.toMatch(/checked:/);
  const apart = describe({ ...base, plan: { ...plan, core_checked: null, checked_at: at("09:40") } });
  expect(apart.facts).toEqual(expect.arrayContaining(["Heinzelmännchen checked: 10:32", "Plugins checked: 09:40"]));
  const earlier = describe({ ...base, plan: { ...plan, checked_at: at("10:10") } });
  expect(earlier.lastChecked).toBe("Last checked 10:10 · Heinzelmännchen and plugins");
  // While a check fails, the time is the last one that worked, and the line says so.
  expect(describe({ ...base, plan: { ...plan, plugins_checked: false } }).lastChecked).toBe(
    "Last good check 10:32 · Heinzelmännchen only",
  );
  expect(describe({ ...base, status: { ...status, check_failed: true } }).lastChecked).toBe(
    "Last good check 10:32 · Heinzelmännchen and plugins",
  );
  // The server's own look counts for hz when it answered: on Dev it is the only one that asks.
  const dev = describe({
    ...base,
    channel: "dev",
    status: { ...status, last_ok_at: null },
    plan: { ...plan, checked_at: at("10:38") },
  });
  expect(dev.lastChecked).toBe("Last checked 10:38 · Heinzelmännchen and plugins");
  expect(dev.facts).toContain("It checks by itself about every 5 minutes.");
  expect(
    describe({ ...base, status: { ...status, last_ok_at: null }, plan: { ...plan, core_checked: null } }).lastChecked,
  ).toBe("Last checked 10:32 · plugins only");
  expect(describe({ ...base, status: undefined, plan: undefined }).lastChecked).toBeNull();
});

it("says that a release which didn't start is not tried again while the plugins go on", () => {
  const why =
    "hz 0.9.29 ended by itself with exit code 1 after 3 seconds. It is not tried again by itself; a newer hz is, and plugins go on updating.";
  const view = describe({
    ...base,
    status: newer,
    plan: {
      ...plan,
      core_held: "0.9.29",
      core_held_reason: why,
      last_failure: { at: hoursAgo(8), reason: "hz 0.9.29 ended by itself with exit code 1 after 3 seconds" },
    },
  });
  expect(view.waitingWhy).toBe(why);
});

it("says when a new hz comes while Stable pauses between two restarts", () => {
  const line =
    "hz 0.9.29 installs from 2026-12-22 22:10 UTC: on Stable automatic updates restart hz at most every 12 hours.";
  const next = new Date(now.getTime() + 3 * 3_600_000);
  const view = describe({
    ...base,
    status: newer,
    plan: { ...plan, phase: "waiting", core: "0.9.29", next_window_at: next.toISOString(), plugins_held: [line] },
  });
  expect(view.headline).toBe(`0.9.29 installs by itself after ${whenText(next, now)}`);
  expect(view.facts).toContain(line);
});

it("tells the facts for the details, with each plugin release that waits in the server's words", () => {
  const view = describe({
    ...base,
    status: newer,
    plan: { ...plan, phase: "waiting", core: "0.9.29", plugins_held: ["heinzel-sm 0.4.5 waits: it is too new."] },
  });
  expect(view.facts).toEqual([
    "Installed: 0.9.27",
    "Newest: 0.9.29 · installs by itself",
    "heinzel-sm 0.4.5 waits: it is too new.",
    "It checks by itself about every 30 minutes.",
  ]);
  expect(describe(base).facts[1]).toBe("Newest: 0.9.27 · installed");
  expect(describe({ ...base, status: { ...status, latest: null } }).facts[1]).toBe("Newest: unknown");
  const off = describe({ ...base, status: newer, plan: { ...plan, enabled: false, phase: "off" } });
  expect(off.facts).toEqual(["Installed: 0.9.27", "Newest: 0.9.29"]);
  // On main no published version names what a click installs; on Dev the release candidate's version does.
  expect(describe({ ...base, status: newer, channel: "main" }).facts[1]).toBe(
    "Follows the main channel: its newest build",
  );
  expect(describe({ ...base, status: newer, channel: "dev" }).facts[1]).toBe(
    "Newest: 0.9.29 · does not install by itself yet",
  );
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
  expect(view.rows[0]?.text).toBe("It tries again by itself, or use Check for updates.");
  expect(view.lastChecked).toBe("Last checked 06:00 · Heinzelmännchen and plugins");
  expect(view.canRetry).toBe(true);
});

it("says a failed check could not run, with the last good one, and offers a retry", () => {
  const view = describe({ ...base, status: { ...status, check_failed: true, checked_at: at("10:39") } });
  expect(view.headline).toBe("Couldn't check for updates right now");
  expect(view.rows[0]).toMatchObject({ text: "It tries again by itself, or use Check for updates.", tone: "off" });
  expect(view.lastChecked).toBe("Last good check 10:32 · Heinzelmännchen and plugins");
  expect(view.canRetry).toBe(true);
  expect(JSON.stringify(view)).not.toMatch(/unavailable/i);
});

it("shows why a check or an update failed instead of saying nothing", () => {
  const core = describe({
    ...base,
    status: { ...status, check_failed: true },
    plan: { ...plan, core_checked: false, error: "hz: rate-limited" },
  });
  expect(core.rows[0]).toMatchObject({
    text: "hz: rate-limited",
    detail: "It tries again by itself, or use Check for updates.",
  });
  expect(core.lastChecked).toBe("Last good check 10:32 · Heinzelmännchen and plugins");
  const plugins = describe({ ...base, plan: { ...plan, plugins_checked: false, error: "plugins: offline" } });
  expect(plugins.rows.find((row) => row.id === "plugins")?.detail).toBe("plugins: offline");
  expect(plugins.tone).not.toBe("ok");
});

it("says there has been no successful check yet, and checks while the first answer is awaited", () => {
  const never = describe({ ...base, status: { ...status, last_ok_at: null, check_failed: true } });
  expect(never.headline).toBe("Couldn't check for updates right now");
  expect(never.rows[0]?.text).toBe("No successful check yet.");
  expect(never.lastChecked).toBe("Last good check 10:32 · plugins only");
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
    "Nothing to do: this happens by itself.",
    "heinzel-weather 0.9.3 installs by itself",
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
  const waits = { ...plan, phase: "waiting" as const, core: "0.9.29", next_window_at: at("15:15") };
  const view = describe({ ...base, status: newer, plan: { ...waits, last_failure: failure } });
  expect(view.headline).toBe("Automatic update to 0.9.29 failed · 09:15");
  expect(view.rows.find((row) => row.id === "last-failure")).toMatchObject({
    tone: "off",
    text: "uv failed: a file exited 2",
    logs: true,
  });
  const told = describe({
    ...base,
    status: newer,
    plan: { ...waits, last_failure: failure, message: "The automatic update didn't work." },
  });
  expect(told.headline).toBe("Automatic update to 0.9.29 failed · 09:15");
  expect(told.rows.map((row) => row.id)).toEqual(["message", "next"]);
  expect(told.rows[0]).toMatchObject({ logs: true });
  expect(describe({ ...base, plan: { ...plan, last_failure: null } }).kind).toBe("current");
});

it("names the command for an update that did not finish, with automatic updates off too", () => {
  // Half of another version is installed: the server stays on this one, and only a person can repair it.
  const words =
    "An update of Heinzelmännchen did not finish. Run this in a terminal: uvx --from heinzel@latest hz-install";
  const stuck = { ...plan, message: words, last_failure: { at: at("09:15"), reason: words } };
  const off = { enabled: false, phase: "off" as const, reason: "Automatic updates are off." };
  for (const now of [stuck, { ...stuck, ...off }, { ...stuck, ...off, message: null }]) {
    const view = describe({ ...base, status: { ...status, installed: "0.9.30" }, plan: now });
    expect(view.rows.filter((row) => `${row.text} ${row.detail ?? ""}`.includes(words))).toHaveLength(1);
  }
});

it("forgets a failure, and what the server said about it, once an update went through since (bead ctj0s)", () => {
  const failure = { at: at("08:47"), reason: "The installed tool metadata does not match" };
  const plan_ = {
    ...plan,
    last_failure: failure,
    message: "It will try again in 6 hours.",
    next_window_at: at("08:50"),
  };
  const view = (installed_at: string) => describe({ ...base, status: { ...status, installed_at }, plan: plan_ });
  expect(view(at("08:55")).rows).toEqual([]);
  expect(view(at("08:40")).rows.map((row) => row.id)).toEqual(["last-failure"]);
});

it("says a recorded failure as a past event once nothing waits to install (an owner's Mac, bead c6dbr)", () => {
  // The server still holds a failure, its retry time is over, its message is gone, and this version is the newest.
  const failure = { at: hoursAgo(9), reason: "uv failed: a file exited 2" };
  const view = describe({ ...base, plan: { ...plan, last_failure: failure, next_window_at: hoursAgo(3) } });
  expect(view.kind).toBe("current");
  expect(view.headline).toBe("Everything is up to date · 0.9.27");
  expect(view.rows).toEqual([
    {
      id: "last-failure",
      tone: "off",
      text: "An automatic update failed earlier · 01:40",
      detail: "uv failed: a file exited 2",
      logs: true,
    },
  ]);
  // The server's stored words about a retry are old news then: they are not repeated.
  const stale = describe({
    ...base,
    plan: {
      ...plan,
      last_failure: failure,
      message: "The automatic update didn't work. It will try again in 6 hours.",
    },
  });
  expect(JSON.stringify(stale)).not.toMatch(/try again in 6 hours|tries again/);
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
