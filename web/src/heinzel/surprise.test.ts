import { describe, expect, it } from "vitest";
import {
  freshColours,
  type Look,
  newcomer,
  START_LOOK,
  SUGGESTED_NAMES,
  sameLook,
  surprise,
  surpriseLook,
} from "./surprise";

/** A random source that walks a fixed list, so a run is the same every time. */
const seeded = (values: number[]) => {
  let at = 0;
  return () => values[at++ % values.length] as number;
};

describe("a look", () => {
  it("has no place for what is only drawn: the type check of the app refuses it", () => {
    const drawn = { ...START_LOOK, mood: "happy" as const };
    // @ts-expect-error a mood is drawn with a look and never saved in one
    const saved: Look = drawn;
    // @ts-expect-error nor is what the Heinzel does just now
    const busy: Look = { ...START_LOOK, state: "working" as const };
    expect(Object.keys(START_LOOK)).not.toContain("mood");
    expect([saved, busy]).toHaveLength(2);
  });
});

describe("surprise me", () => {
  it("never gives the look you have now, over many clicks in a row", () => {
    let look = START_LOOK;
    let seed = 7;
    const random = () => {
      seed = (seed * 16807) % 2147483647;
      return seed / 2147483647;
    };
    for (let click = 0; click < 300; click++) {
      const next = surpriseLook(look, random);
      expect(sameLook(next, look)).toBe(false);
      look = next;
    }
  });

  it("moves on even when every roll hits the current look", () => {
    const roll = surpriseLook(START_LOOK, () => 0);
    expect(
      sameLook(
        roll,
        surpriseLook(START_LOOK, () => 0),
      ),
    ).toBe(true);
    const stuck: Look = {
      age: "baby",
      build: "slim",
      beard: "none",
      hat: "red",
      shirt: "green",
      accessories: ["umbrella", "sunglasses", "glasses", "scarf", "feather"],
    };
    expect(sameLook(roll, stuck)).toBe(true);
    expect(
      sameLook(
        surpriseLook(stuck, () => 0),
        stuck,
      ),
    ).toBe(false);
  });

  it("offers a new one a hat and a shirt nobody wears yet, and any where all are worn", () => {
    const worn: Partial<Look>[] = [{}, { hat: "blue", shirt: "blue" }];
    for (let at = 0; at < 1; at += 0.05) {
      const look = freshColours(worn, () => at);
      expect(["red", "blue"]).not.toContain(look.hat);
      expect(["green", "blue"]).not.toContain(look.shirt);
      expect(look.age).toBe("grown");
    }
    const all = (["red", "rust", "ochre", "green", "teal", "blue", "purple", "slate"] as const).map((hat) => ({ hat }));
    expect(freshColours(all, () => 0).hat).toBe("red");
  });

  it("renames while the name is the suggestion, and keeps a name you typed", () => {
    const fresh = { name: "Helmi", suggested: "Helmi", look: START_LOOK };
    const renamed = surprise(fresh, seeded([0.5]));
    expect(renamed.name).not.toBe("Helmi");
    expect(SUGGESTED_NAMES).toContain(renamed.name as never);
    expect(renamed.suggested).toBe(renamed.name);
    const typed = surprise({ ...fresh, name: "Ada" }, seeded([0.5]));
    expect(typed.name).toBe("Ada");
    expect(typed.suggested).toBe("Helmi");
    expect(sameLook(typed.look, fresh.look)).toBe(false);
    expect(surprise({ ...fresh, name: "" }, seeded([0.5])).name).not.toBe("");
  });
});

describe("who a new Heinzel would be", () => {
  it("is the first suggested one where there is nobody", () => {
    expect(newcomer([])).toEqual({ name: SUGGESTED_NAMES[0], look: START_LOOK });
  });

  it("has a name and a look of its own, and is the same when asked again", () => {
    const second = newcomer(["Helmi"]);
    expect(second.name).toBe("Fritz");
    expect(sameLook(second.look, START_LOOK)).toBe(false);
    expect(newcomer(["Helmi"])).toEqual(second);
    expect(newcomer(["Fritz"]).name).toBe("Helmi");
  });

  it("finds a name when all of them are taken", () => {
    expect(SUGGESTED_NAMES).not.toContain(newcomer(SUGGESTED_NAMES).name);
  });
});
