import { describe, expect, it } from "vitest";
import { sensedRows } from "./sheet";

const said = (now: Record<string, unknown>, known: Record<string, unknown> = {}) =>
  Object.fromEntries(sensedRows(now, known).map((row) => [row.key, row]));

describe("what a Heinzel senses, as one reads it", () => {
  it("counts one other Heinzel as one, and never the Heinzel itself", () => {
    expect(said({ heinzels: { others_here: 1 } }).heinzels?.now).toBe("1 other Heinzel here");
    expect(said({ heinzels: { others_here: 3 } }).heinzels?.now).toBe("3 other Heinzels here");
    // A line from before 28 December 2026 counted the Heinzel itself as well.
    expect(said({ heinzels: { here_with_you: 1 } }).heinzels?.now).toBe("No other Heinzel here");
    expect(said({ heinzels: { here_with_you: 3 } }).heinzels?.now).toBe("2 other Heinzels here");
  });

  it("tells what it is and where it runs in one order", () => {
    const now = {
      power: "on battery, 62%",
      your_mac: {
        running: "2 days 3 h, started Sat 2026-12-26 07:35",
        awake: "4 min",
        system: "macOS 27.2 (26B1)",
        disk: "1 of 2 GB free",
      },
      lives_on: { computer: "Studio" },
      runs_on: { model: "Sonnet 5.6", version: "claude-sonnet-5-6", effort: "high", through: "Claude Code" },
    };
    const rows = sensedRows(now, {});
    expect(rows.map(({ key }) => key)).toEqual(["runs_on", "lives_on", "mac_since", "power", "mac_has"]);
    expect(rows.map(({ now: is }) => is)).toEqual([
      "Sonnet 5.6; claude-sonnet-5-6; effort high; Claude Code",
      "Studio",
      "for 2 days 3 h, started Sat 2026-12-26 07:35; awake: 4 min",
      "on battery, 62%",
      "macOS 27.2 (26B1); disk: 1 of 2 GB free",
    ]);
    expect(rows.filter(({ asked }) => asked).map(({ key }) => key)).toEqual(["mac_has"]);
  });

  it("tells how warm its Mac is in a row of its own, as it is now", () => {
    const warm = {
      processor: "62 °C on average over its cores, the hottest 71 °C",
      graphics: "55 °C",
      fan: "1,360 rpm, 28% of its most (4,900 rpm)",
      heat: "macOS doesn't slow it for heat",
    };
    const rows = said({
      load: "calm (1.0 on 10 cores)",
      power: "plugged in",
      your_mac: { ...warm, system: "macOS 27" },
    });
    expect(Object.keys(rows)).toEqual(["load", "mac_heat", "power", "mac_has"]);
    expect(rows.mac_heat).toMatchObject({
      label: "Heat",
      now: `processor: ${warm.processor}; graphics: 55 °C; fan: ${warm.fan}; ${warm.heat}`,
      heard: null,
      asked: false,
    });
    expect(said({ your_mac: { system: "Linux 6.1" } })).not.toHaveProperty("mac_heat");
    expect(said({ your_mac: { fan: "no fan" } }).mac_heat?.now).toBe("no fan");
  });

  it("never says that it last heard another power, for it hears that with every question", () => {
    expect(said({ power: "plugged in, battery 80%" }, { power: "on battery" }).power?.heard).toBeNull();
    expect(said({ net: "away" }, { net: "there again" }).net?.heard).toBe("there again");
  });
});
