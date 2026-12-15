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
  const aim = target(plan("0.9.94", [sm, plugin("heinzel-clock", "0.9.17")]), { ...auto, core: "0.9.94" });
  expect(aim.label).toBe("Update to 0.9.94");
  expect(aim.line).toBe("Installs Heinzelmännchen 0.9.94 and heinzel-sm 0.4.5, then restarts");
  expect(aim.unchecked).toBeNull();
  // The token of the same plan goes with the install: the server installs exactly this or nothing.
  expect(aim.token).toBe("plan-0.9.94");
  expect(aim.core).toBe("0.9.94");
});

it("says before the click that the newest release is not safety-checked yet", () => {
  // The owner's Mac: automatic updates looked, and would not install 0.9.94 themselves yet.
  const aim = target(plan("0.9.94", [sm]), { ...auto, core: null, core_held: "0.9.93" });
  expect(aim.unchecked).toBe("0.9.94");
  expect(aim.label).toBe("Update to 0.9.94…");
  expect(JSON.stringify(aim)).not.toContain("0.9.93");
  // An older release that passed its checks installs by itself; the click still takes the newest, so it still asks.
  expect(target(plan("0.9.94"), { ...auto, core: "0.9.93" }).unchecked).toBe("0.9.94");
});

it("claims nothing about safety checks nobody asked for", () => {
  const off = { ...auto, enabled: false, phase: "off" as const };
  expect(target(plan("0.9.94"), off).unchecked).toBeNull();
  expect(target(plan("0.9.94"), { ...auto, core_checked: false }).unchecked).toBeNull();
  expect(target(plan("0.9.94"), { ...auto, core_checked: null }).unchecked).toBeNull();
  expect(target(plan("0.9.94"), undefined).unchecked).toBeNull();
  expect(target(plan("0.9.94"), auto, true).unchecked).toBeNull();
  expect(target(plan("0.9.94"), off).label).toBe("Update to 0.9.94");
});

it("names plugin-only updates by their count, and one plugin by its name in the line", () => {
  const one = target(plan("0.9.92", [sm]), auto);
  expect([one.label, one.line]).toEqual(["Update 1 plugin", "Installs heinzel-sm 0.4.5, then restarts"]);
  const two = target(plan("0.9.92", [sm, hm]), auto);
  expect([two.label, two.line]).toEqual(["Update 2 plugins", "Installs 2 plugin updates, then restarts"]);
  const both = target(plan("0.9.94", [sm, hm]), { ...auto, core: "0.9.94" });
  expect(both.line).toBe("Installs Heinzelmännchen 0.9.94 and 2 plugin updates, then restarts");
  expect(both.plugins).toEqual([
    { name: "heinzel-sm", from: "0.4.4", to: "0.4.5" },
    { name: "heinzel-hm", from: "0.3.45", to: "0.3.46" },
  ]);
});

it("offers nothing when nothing would change, and says why", () => {
  const aim = target(plan("0.9.92", [plugin("heinzel-clock", "0.9.17")]), auto);
  expect(aim.changes).toBe(false);
  expect(aim.label).toBe("Nothing to install");
  expect(aim.line).toBe("Nothing to install: everything is already newest.");
  expect(target(plan(null), auto).changes).toBe(false);
});

it("still offers an update that only asks plugins again or moves them to their release", () => {
  const branch = plugin("heinzel-acme", "0.2.0", { action: "refresh" });
  const moving = plugin("heinzel-google", "0.9.17", { moves_to: "heinzel-google>=0.9.17" });
  for (const plugins of [[branch], [moving]]) {
    const aim = target(plan("0.9.92", plugins), auto);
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
      plugin("heinzel-edge", "0.3.0", { action: "refresh" }),
    ]),
    auto,
  );
  const names = (plugins: SchemaPluginPlan[]) => plugins.map((entry) => entry.distribution);
  expect(aim.plugins.map((entry) => entry.name)).toEqual(["heinzel-sm"]);
  expect(names(aim.current)).toEqual(["heinzel-clock", "heinzel-google"]);
  expect(names(aim.migrating)).toEqual(["heinzel-google"]);
  expect(names(aim.staying)).toEqual(["heinzel-acme", "heinzel-gone"]);
  expect(names(aim.refreshed)).toEqual(["heinzel-edge"]);
});
