import { describe, expect, it } from "vitest";
import type { SchemaChatSection } from "@/api/schema";
import { axisOf, bars, placeAt, scale, sectionAt, yOf } from "./axis";

const HOUR = 3_600_000;
const start = Date.parse("2026-10-05T08:00:00Z");
/** A chat of bursts, `hours` apart. */
const chat = (counts: number[], hours = 24): SchemaChatSection[] => {
  let place = 1;
  return counts.map((count, index) => {
    const at = start + index * hours * HOUR;
    const one = {
      ...{ place, end: place + count - 1, count, kind: "talk" as const, title: "", by: "" as const, first: `${index}` },
      ...{ at: new Date(at).toISOString(), until: new Date(at + 600_000).toISOString(), jobs: [], runs: 0 },
    };
    place += count;
    return one;
  });
};

describe("the rail's time", () => {
  it("finds back every message it has a place for, from the first to the last", () => {
    const axis = axisOf(chat([1, 40, 3, 900, 2]));
    expect(yOf(axis, 1)).toBe(0);
    expect(yOf(axis, 946)).toBe(1);
    for (const place of [1, 2, 41, 42, 44, 45, 500, 944, 945, 946])
      expect(Math.round(placeAt(axis, yOf(axis, place)).place)).toBe(place);
  });

  it("only grows from one message to the next", () => {
    const axis = axisOf(chat(Array.from({ length: 300 }, (_, index) => 1 + (index % 17))));
    let before = -1;
    for (let place = 1; place <= 2000; place += 7) {
      const y = yOf(axis, place);
      expect(y).toBeGreaterThanOrEqual(before);
      before = y;
    }
  });

  it("makes a quiet month a small step", () => {
    const sections = chat([10, 10, 10]);
    const [, , third] = sections;
    if (third) third.at = third.until = new Date(start + 90 * 24 * HOUR).toISOString();
    const { tops, ends } = axisOf(sections);
    expect((tops[2] ?? 0) - (ends[1] ?? 0)).toBeLessThan(0.2);
  });

  it("leads to the section below a gap only from its beginning on", () => {
    const axis = axisOf(chat([4, 4]));
    const gap = ((axis.ends[0] ?? 0) + (axis.tops[1] ?? 0)) / 2;
    expect(placeAt(axis, gap)).toEqual({ index: 0, place: 4 });
    expect([-3, 0, 1, 9].map((y) => placeAt(axis, y).index)).toEqual([0, 0, 1, 1]);
    expect([0, 1, 4, 5, 99].map((place) => sectionAt(axis, place))).toEqual([0, 0, 0, 1, 1]);
  });

  it("has nothing to say about an empty chat", () => {
    const axis = axisOf([]);
    expect([yOf(axis, 1), placeAt(axis, 0.5).index, bars(axis, 600, 10), scale(axis, 600, "UTC")]).toEqual([
      1,
      -1,
      "",
      [],
    ]);
  });
});

describe("what is drawn", () => {
  it("shares the pixels: a thousand sections are no thousand bars", () => {
    const path = bars(axisOf(chat(Array.from({ length: 1000 }, () => 5))), 600, 10);
    expect(path.split("M").length - 1).toBeLessThanOrEqual(200);
  });

  it("names days in a short chat and months in a long one, never closer than there is room", () => {
    const short = scale(axisOf(chat([9, 9, 9])), 600, "UTC");
    expect(short.map(({ words }) => words)).toEqual(["Mon 5", "Tue 6", "Wed 7"]);
    const long = scale(axisOf(chat(Array.from({ length: 400 }, () => 5))), 300, "UTC");
    expect(long.at(-1)?.words).toMatch(/^Nov.*27$/);
    long.reduce((before, mark) => {
      expect(mark.y - before.y).toBeGreaterThanOrEqual(28);
      return mark;
    });
  });
});
