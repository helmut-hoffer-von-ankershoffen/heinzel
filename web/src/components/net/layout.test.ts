import { describe, expect, it } from "vitest";
import { filling, nextSpot, spots, through, viewOf } from "./layout";

const ids = Array.from({ length: 300 }, (_, index) => `n-${index}`);
const lines = ids.slice(1).map((id, index) => ({ source: id, target: `n-${Math.floor(index / 3)}` }));
const apart = (at: ReturnType<typeof spots>, a: string, b: string) => {
  const [one, other] = [at.get(a), at.get(b)];
  return one && other ? Math.hypot(one.x - other.x, one.y - other.y) : 0;
};

describe("the places of the dots", () => {
  it("are the same each time", () => {
    expect(spots(ids, lines)).toEqual(spots(ids, lines));
  });
  it("keep 300 dots apart", () => {
    const at = spots(ids, lines);
    let least = Number.POSITIVE_INFINITY;
    ids.forEach((a, index) => {
      for (const b of ids.slice(index + 1)) least = Math.min(least, apart(at, a, b));
    });
    expect(least).toBeGreaterThan(12);
  });
  it("put what is linked closer than what is not", () => {
    const at = spots(
      ["a", "b", "c", "d"],
      [
        { source: "a", target: "b" },
        { source: "c", target: "d" },
      ],
    );
    expect(apart(at, "a", "b")).toBeLessThan(apart(at, "a", "c"));
    expect(apart(at, "c", "d")).toBeLessThan(apart(at, "b", "d"));
  });
  it("put the one asked for into the middle, and leave it there", () => {
    const at = spots(ids.slice(0, 40), lines.slice(0, 39), "n-7");
    expect(at.get("n-7")).toEqual({ x: 0, y: 0 });
    expect(apart(at, "n-7", "n-8")).toBeGreaterThan(12);
  });
  it("do without a line whose other end isn't there, and with a single note", () => {
    expect(spots(["a"], [{ source: "a", target: "gone" }]).size).toBe(1);
    expect(spots([], []).size).toBe(0);
  });
});

it("goes to the next dot in the direction of the key", () => {
  const at = new Map([
    ["a", { x: 0, y: 0 }],
    ["right", { x: 50, y: 5 }],
    ["far", { x: 200, y: 0 }],
    ["up", { x: 5, y: -60 }],
  ]);
  expect(nextSpot(at, "a", "ArrowRight")).toBe("right");
  expect(nextSpot(at, "a", "ArrowUp")).toBe("up");
  expect(nextSpot(at, "a", "ArrowLeft")).toBeNull();
});

it("looks so that every dot stands inside the box, with room for its name", () => {
  for (const count of [1, 5, 300])
    for (const [width, height] of [
      [358, 560],
      [700, 640],
    ] as const) {
      const at = spots(ids.slice(0, count), lines.slice(0, count - 1));
      const { x, y, zoom } = viewOf(at, width, height);
      for (const spot of at.values()) {
        expect(spot.x * zoom + x).toBeGreaterThanOrEqual(63);
        expect(spot.x * zoom + x).toBeLessThanOrEqual(width - 63);
        expect(spot.y * zoom + y).toBeGreaterThanOrEqual(35);
        expect(spot.y * zoom + y).toBeLessThanOrEqual(height - 111);
      }
    }
});

it("is drawn out to the shape of its box, and what stands in the middle stays there", () => {
  const at = spots(ids.slice(0, 12), lines.slice(0, 11), "n-0");
  const shape = (all: ReturnType<typeof spots>) => {
    const [x, y] = [[...all.values()].map((one) => one.x), [...all.values()].map((one) => one.y)];
    return (Math.max(...y) - Math.min(...y)) / (Math.max(...x) - Math.min(...x));
  };
  expect(shape(filling(at, 358, 600))).toBeGreaterThan(shape(at));
  expect(shape(filling(at, 900, 400))).toBeLessThan(shape(at));
  expect(filling(at, 358, 600).get("n-0")).toEqual({ x: 0, y: 0 });
});

it("knows whether a line runs through a name", () => {
  const name = [-20, 20, 20, 38] as const;
  expect(through({ x: 0, y: 0 }, { x: 5, y: 200 }, name)).toBe(true);
  expect(through({ x: 0, y: 0 }, { x: 0, y: -200 }, name)).toBe(false);
  expect(through({ x: 0, y: 0 }, { x: 200, y: 60 }, name)).toBe(false);
  expect(through({ x: 0, y: 0 }, { x: 0, y: 10 }, name)).toBe(false);
});
