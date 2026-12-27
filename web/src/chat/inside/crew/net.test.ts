import { describe, expect, it } from "vitest";
import { around, type CrewNet, endsOf, type Line, nameOn } from "./net";

const who = (heinzel: string, workspace = "") => ({
  heinzel,
  name: heinzel,
  workspace,
  workspace_name: workspace && "birch",
});
const line = (one: string, other: string | null, topic = ""): Line => ({
  one: who(one),
  other: other === null ? null : who(other),
  topic,
  messages: 1,
  last: null,
  follows: false,
});
const net = (lines: Line[]): CrewNet => ({ heinzels: [], topics: [], lines, left_out: 0, missing: [] });

describe("what stands around the middle", () => {
  const all = net([
    line("helmi", "nele"),
    line("nele", null, "choir"),
    line("helmi", null, "choir"),
    line("nele", "ida"),
  ]);
  it("is its own lines and those among its neighbours, not what is further away", () => {
    expect(around(all, "/helmi").map(endsOf)).toEqual([
      ["/helmi", "/nele"],
      ["/nele", "#choir"],
      ["/helmi", "#choir"],
    ]);
  });
  it("is everything without a middle, and nothing for one who said nothing", () => {
    expect(around(all, null)).toHaveLength(4);
    expect(around(all, "/bruno")).toEqual([]);
  });
});

it("names the Mac of a Heinzel that lives elsewhere", () => {
  expect(nameOn(who("Ada", "ws-1"))).toContain("birch");
  expect(nameOn(who("Nele"))).toBe("Nele");
});
