import { describe, expect, it } from "vitest";
import { fitFooter, footerWidths, wordWidths } from "./footerFit";

const items = [
  { id: "version", width: 48, priority: 0, pinned: true },
  { id: "daemon", width: 24, priority: 30 },
  { id: "update", width: 24, priority: 100 },
  { id: "health", width: 24, priority: 90 },
  { id: "clock", width: 80, priority: 0, pinned: true },
  { id: "worded", width: 20, priority: 0 },
];

describe("footer fit from measured content", () => {
  it("keeps every icon at narrow widths when its actual content fits", () => {
    expect(fitFooter(375, items, 8, 24)).toEqual({ visible: items.map((item) => item.id), hidden: [] });
    expect(fitFooter(260, items, 8, 24).hidden).toEqual([]);
  });
  it("reserves space for More and retains the highest-priority control without moving the clock/version", () => {
    expect(fitFooter(220, items, 8, 24)).toEqual({
      visible: ["version", "update", "clock"],
      hidden: ["daemon", "health", "worded"],
    });
  });
  it("does not let one wide meter group hide smaller controls that still fit", () => {
    const wide = [...items.slice(0, 1), { id: "resources", width: 160, priority: 60 }, ...items.slice(1)];
    const fit = fitFooter(280, wide, 8, 24);
    expect(fit.hidden).toContain("resources");
    expect(fit.visible).toEqual(["version", "daemon", "update", "health", "clock"]);
  });
  it("has no overflow button when all content just fits, and keeps stable source order within selected controls", () => {
    expect(fitFooter(260, items, 8, 24).hidden).toEqual([]);
    expect(fitFooter(259, items, 8, 24).hidden.length).toBeGreaterThan(0);
    expect(fitFooter(300, [...items].reverse(), 8, 24).visible).toEqual([...items].reverse().map((item) => item.id));
  });
  it("breaks equal-priority ties by canonical id regardless of registration order", () => {
    const tied = [
      { id: "zeta:status", width: 24, priority: 40 },
      { id: "alpha:status", width: 24, priority: 40 },
      { id: "omega:status", width: 24, priority: 40 },
    ];
    for (const order of [tied, [...tied].reverse()]) {
      const result = fitFooter(56, order, 8, 24);
      expect(result.visible).toEqual(["alpha:status"]);
      expect(result.hidden.toSorted()).toEqual(["omega:status", "zeta:status"]);
    }
  });
  it("takes a word away before hiding a status control and expands it again when room returns", () => {
    const worded = [{ id: "worded", expanded: 180, compact: 20, rank: 0 }];
    const narrow = footerWidths(375, items, 8, worded);
    expect(narrow.worded).toEqual([]);
    expect(fitFooter(375, narrow.items, 8, 24).hidden).toEqual([]);
    const wide = footerWidths(500, narrow.items, 8, worded);
    expect(wide.worded).toEqual(["worded"]);
    expect(wide.items.find((item) => item.id === "worded")?.width).toBe(180);
  });
  it("ignores not-yet-rendered controls, rather than reserving phantom gaps", () => {
    expect(fitFooter(260, [...items, { id: "pending", width: 0, priority: 50 }], 8, 24).hidden).toEqual([]);
  });
  it("keeps the word when unresolved controls add no actual width or gap", () => {
    const measured = [
      { id: "version", width: 40, priority: 0, pinned: true },
      { id: "pending", width: 0, priority: 0 },
      { id: "worded", width: 72, priority: 0 },
    ];
    const result = footerWidths(120, measured, 8, [{ id: "worded", expanded: 72, compact: 0, rank: 0 }]);
    expect(result.worded).toEqual(["worded"]);
    expect(fitFooter(120, result.items, 8, 24)).toEqual({ visible: ["version", "worded"], hidden: [] });
  });
  it("comes to rest: what one look decides, the next look leaves", () => {
    // Measured on a phone held sideways, where two words changed places at every frame.
    const parts = [
      { id: "changed", icon: 24, word: 106.188, rank: 100 },
      { id: "updates", icon: 24, word: 130.703, rank: 30 },
      { id: "heinzels", icon: 33.234, word: 113.859, rank: 20 },
      { id: "health", icon: 24, word: 91.844, rank: 100 },
      { id: "meeting", icon: 32, word: 60.281, rank: 200 },
      { id: "sharing", icon: 24, word: 57.875, rank: 0 },
      { id: "daemon", icon: 24, word: 203.406, rank: 0 },
    ];
    for (let available = 300; available < 1200; available += 1) {
      const look = (worded: string[]) => {
        const seen = parts.map(({ id, icon, word, rank }) => {
          const width = Math.max(32, icon + (worded.includes(id) ? word : 0));
          return { id, rank, width, priority: 0, ...wordWidths(width, word, worded.includes(id), 32) };
        });
        return footerWidths(available, [{ id: "version", width: 80.953, priority: 0 }, ...seen], 8, seen).worded;
      };
      let worded: string[] = [];
      for (let turn = 0; turn < parts.length; turn++) worded = look(worded);
      expect(look(worded)).toEqual(worded);
    }
  });
  it("gives the words out by rank, each only while every control keeps its place", () => {
    const icons = ["health", "updates", "waiting"].map((id) => ({ id, width: 32, priority: 0 }));
    const words = [
      { id: "updates", expanded: 90, compact: 32, rank: 100 },
      { id: "health", expanded: 110, compact: 32, rank: 190 },
      { id: "waiting", expanded: 100, compact: 32, rank: 140 },
    ];
    const at = (width: number) => footerWidths(width, icons, 4, words).worded;
    expect(at(308)).toEqual(["health", "updates", "waiting"]);
    expect(at(307)).toEqual(["health", "waiting"]);
    expect(at(182)).toEqual(["health"]);
    // Room for a shorter word of a lower rank is still room.
    expect(at(181)).toEqual(["waiting"]);
    expect(at(104)).toEqual([]);
    expect(at(90)).toEqual([]);
  });
});
