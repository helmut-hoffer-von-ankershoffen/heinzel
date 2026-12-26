import { expect, it } from "vitest";
import type { SchemaPluginPlan, SchemaUpdatePlan } from "@/api/client";
import type { AutoUpdateStatus } from "./autoUpdateApi";
import { target } from "./updateTarget";

const plugin = (distribution: string, installed: string, patch: Partial<SchemaPluginPlan> = {}): SchemaPluginPlan => ({
  distribution,
  installed,
  target: null,
  action: "current",
  detail: "",
  ...patch,
});
const plan = (latest: string | null, plugins: SchemaPluginPlan[] = []): SchemaUpdatePlan => ({
  current: "0.9.92",
  latest,
  core: "",
  desktop: false,
  desktop_running: false,
  daemon: true,
  plugins,
  token: `plan-${latest}`,
});
const auto: AutoUpdateStatus = {
  enabled: true,
  reason: null,
  phase: "idle",
  version: "0.9.92",
  core: null,
  plugins: {},
  seconds_left: null,
  apply_at: null,
  next_window_at: null,
  postponements: 0,
  message: null,
  core_checked: true,
  plugins_checked: true,
};
const sm = plugin("heinzel-sm", "0.4.4", { action: "update", target: "0.4.5" });
const hm = plugin("heinzel-hm", "0.3.45", { action: "update", target: "0.3.46" });

it("names the exact version the click installs, on the button and in the line above it", () => {
  const aim = target(plan("0.9.94", [sm, plugin("heinzel-clock", "0.9.17")]), { auto: { ...auto, core: "0.9.94" } });
  expect(aim.label).toBe("Update to 0.9.94");
  expect(aim.line).toBe("Installs Heinzelmännchen 0.9.94 and heinzel-sm 0.4.5, then restarts");
  expect(aim.unchecked).toBeNull();
  // The token of the same plan goes with the install: the server installs exactly this or nothing.
  expect(aim.token).toBe("plan-0.9.94");
  expect(aim.core).toBe("0.9.94");
});

it("says before the click that automatic updates do not install the newest release yet", () => {
  // The owner's Mac: automatic updates looked, and would not install 0.9.94 themselves yet.
  const aim = target(plan("0.9.94", [sm]), { auto: { ...auto, core: null, core_held: "0.9.93" } });
  expect(aim.unchecked).toBe("0.9.94");
  expect(aim.label).toBe("Update to 0.9.94…");
  expect(JSON.stringify(aim)).not.toContain("0.9.93");
  // An older release that passed its checks installs by itself; the click still takes the newest, so it still asks.
  expect(target(plan("0.9.94"), { auto: { ...auto, core: "0.9.93" } }).unchecked).toBe("0.9.94");
});

it("claims nothing about a release nobody asked about", () => {
  const off = { ...auto, enabled: false, phase: "off" as const };
  expect(target(plan("0.9.94"), { auto: off }).unchecked).toBeNull();
  expect(target(plan("0.9.94"), { auto: { ...auto, core_checked: false } }).unchecked).toBeNull();
  expect(target(plan("0.9.94"), { auto: { ...auto, core_checked: null } }).unchecked).toBeNull();
  expect(target(plan("0.9.94")).unchecked).toBeNull();
  expect(target(plan("0.9.94"), { auto, channel: "dev" }).unchecked).toBeNull();
  expect(target(plan("0.9.94"), { auto: off }).label).toBe("Update to 0.9.94");
});

it("names main's build, never the stable version the click does not install", () => {
  // On main the plan's `latest` is the newest stable release; the install takes the branch's newest build.
  const channel = "main";
  const aim = target(plan("0.9.94", [sm]), { auto, channel });
  expect(aim.core).toBeNull();
  expect(aim.build).toBe(channel);
  expect(aim.label).toBe("Get the newest main build");
  expect(aim.line).toBe("Installs the newest main build of Heinzelmännchen and heinzel-sm 0.4.5, then restarts");
  expect(`${aim.label} ${aim.line}`).not.toContain("0.9.94");
  expect(aim.unchecked).toBeNull();
  expect(aim.changes).toBe(true);
  expect(aim.token).toBe("plan-0.9.94");
  // Nothing newer is published, yet the channel's build may be: the click is still offered.
  expect(target(plan("0.9.92"), { auto, channel }).changes).toBe(true);
});

it.each(["beta", "dev"])("names on %s the version that passed its tests, and nothing when none is newer", (channel) => {
  // Automatic updates have not looked at it yet; the plan asked for its tests itself, so nothing is left to confirm.
  const aim = target(plan("0.9.99rc74", [sm]), { auto, channel });
  expect([aim.core, aim.build, aim.unchecked]).toEqual(["0.9.99rc74", null, null]);
  expect(aim.label).toBe("Update to 0.9.99rc74");
  expect(aim.line).toBe("Installs Heinzelmännchen 0.9.99rc74 and heinzel-sm 0.4.5, then restarts");
  expect(target(plan("0.9.99rc74"), { auto, channel, mode: "optional" }).line).toBe(
    "To skip the wait: installs Heinzelmännchen 0.9.99rc74, then restarts",
  );
  // The newest one did not pass, so the plan has no target: there is no button that says otherwise.
  const failed = { ...plan("0.9.99rc74"), current: "0.9.99rc74", target: null };
  const stays = target(failed, { auto, channel });
  expect([stays.core, stays.changes, stays.label]).toEqual([null, false, "Nothing to install"]);
});

it("offers the click as an option beside automatic updates, and as a second try after their failure", () => {
  const waits = target(plan("0.9.94", [sm]), { auto, mode: "optional" });
  expect(waits.label).toBe("Install 0.9.94 now…");
  expect(waits.line).toBe("To skip the wait: installs Heinzelmännchen 0.9.94 and heinzel-sm 0.4.5, then restarts");
  const cleared = target(plan("0.9.94"), { auto: { ...auto, core: "0.9.94" }, mode: "optional" });
  expect(cleared.label).toBe("Install 0.9.94 now");
  expect(target(plan("0.9.92", [sm]), { auto, mode: "optional" }).label).toBe("Install now");
  expect(target(plan("0.9.94"), { auto: { ...auto, core: "0.9.94" }, mode: "retry" }).label).toBe("Try 0.9.94 again");
});

it("names plugin-only updates by their count, and one plugin by its name in the line", () => {
  const one = target(plan("0.9.92", [sm]), { auto });
  expect([one.label, one.line]).toEqual(["Update 1 plugin", "Installs heinzel-sm 0.4.5, then restarts"]);
  const two = target(plan("0.9.92", [sm, hm]), { auto });
  expect([two.label, two.line]).toEqual(["Update 2 plugins", "Installs 2 plugin updates, then restarts"]);
  const both = target(plan("0.9.94", [sm, hm]), { auto: { ...auto, core: "0.9.94" } });
  expect(both.line).toBe("Installs Heinzelmännchen 0.9.94 and 2 plugin updates, then restarts");
  expect(both.plugins).toEqual([
    { name: "heinzel-sm", from: "0.4.4", to: "0.4.5", detail: null },
    { name: "heinzel-hm", from: "0.3.45", to: "0.3.46", detail: null },
  ]);
});

it("carries the server's line about a pin that moves with a plugin's update", () => {
  const detail = "Pinned to d71fdfd90152; moves to release 0.3.0, to the commit of its release tag.";
  const pinned = plugin("heinzel-acme", "0.2.0", { action: "update", target: "0.3.0", detail });
  expect(target(plan("0.9.92", [pinned]), { auto }).plugins).toEqual([
    { name: "heinzel-acme", from: "0.2.0", to: "0.3.0", detail },
  ]);
});

it("never offers an older stable release to a newer candidate", () => {
  const ahead = { ...plan("0.9.98"), current: "0.9.99rc18", target: null };
  const aim = target(ahead, { auto });
  expect([aim.core, aim.changes, aim.label]).toEqual([null, false, "Nothing to install"]);
  expect(target({ ...plan("0.9.98"), target: "0.9.98" }, { auto }).core).toBe("0.9.98");
});

it("offers nothing when nothing would change", () => {
  const aim = target(plan("0.9.92", [plugin("heinzel-clock", "0.9.17")]), { auto });
  expect(aim.changes).toBe(false);
  expect(aim.label).toBe("Nothing to install");
  // The headline already says that everything is up to date: no second sentence for it.
  expect(aim.line).toBe("");
  expect(target(plan(null), { auto }).changes).toBe(false);
});

it("still offers an update that only asks plugins again or moves them to their release", () => {
  const branch = plugin("heinzel-acme", "0.2.0", { action: "refresh" });
  const moving = plugin("heinzel-google", "0.9.17", { moves_to: "heinzel-google>=0.9.17" });
  for (const plugins of [[branch], [moving]]) {
    const aim = target(plan("0.9.92", plugins), { auto });
    expect(aim.changes).toBe(true);
    expect(aim.label).toBe("Update anyway…");
    expect(aim.line).toBe("Nothing newer is known; asks the plugins again");
  }
});

it("sorts the plugins once: what changes, what is already newest, what moves, what stays", () => {
  const aim = target(
    plan("0.9.94", [
      sm,
      plugin("heinzel-clock", "0.9.17"),
      plugin("heinzel-google", "0.9.17", { moves_to: "heinzel-google>=0.9.17", detail: "Installed from git; …" }),
      plugin("heinzel-acme", "0.2.0", { action: "kept", detail: "Kept by your choice." }),
      plugin("heinzel-gone", "0.1.0", { action: "unreadable", detail: "Can't read its repository." }),
      plugin("heinzel-sample", "0.3.0", { action: "refresh" }),
    ]),
    { auto },
  );
  const names = (plugins: SchemaPluginPlan[]) => plugins.map((entry) => entry.distribution);
  expect(aim.plugins.map((entry) => entry.name)).toEqual(["heinzel-sm"]);
  // A plugin that moves to its release is counted once, as moving, not as already newest too.
  expect(names(aim.current)).toEqual(["heinzel-clock"]);
  expect(names(aim.migrating)).toEqual(["heinzel-google"]);
  expect(names(aim.staying)).toEqual(["heinzel-acme", "heinzel-gone"]);
  expect(names(aim.refreshed)).toEqual(["heinzel-sample"]);
});
