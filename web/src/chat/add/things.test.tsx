// What goes with a message: it is kept per chat, leaves the row with the words, and comes back when hz never got it.
import { act, renderHook } from "@testing-library/react";
import { beforeEach, expect, it } from "vitest";
import { noteSignIn } from "@/lib/keptDrafts";
import { forgetThings, hasUnsent, pictureOf, sameThings, setTiles, thingIds, tileOf, useThings } from "./things";
import type { Thing, Tile } from "./types";

const chat = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAV";
const plain = { says: "", preview: "", sent: false, here: true, change: false };
const bed: Thing = { ...plain, id: "one", kind: "picture", name: "Garden bed.jpg", bytes: 482_000, preview: "abc" };
const list: Thing = { ...plain, id: "two", kind: "table", name: "Budget.csv", bytes: 900 };
const going: Tile = { key: "k", name: "Plan.pdf", bytes: 9, kind: "pdf", shown: "", state: "going", part: 0.3 };

beforeEach(() => {
  forgetThings();
  sessionStorage.clear();
});

it("lets a message go only once everything is here, and what was refused doesn't hold it up", () => {
  const { result } = renderHook(() => useThings(chat));
  expect(result.current).toMatchObject({ any: false, ready: true, tiles: [] });
  act(() => setTiles(chat, () => [tileOf(bed), going]));
  expect(result.current).toMatchObject({ any: true, ready: false });
  act(() => setTiles(chat, () => [tileOf(bed), { ...going, state: "refused", why: "It is empty." }]));
  expect(result.current).toMatchObject({ any: true, ready: true });
  act(() => setTiles(chat, () => [{ ...going, state: "refused" }]));
  expect(result.current).toMatchObject({ any: false, ready: true });
});

it("takes the things out with the message, keeps their small pictures, and gives them back before later ones", () => {
  const { result } = renderHook(() => useThings(chat));
  act(() => setTiles(chat, () => [tileOf(bed)]));
  expect(hasUnsent(chat)).toBe(true);
  let taken: Thing[] = [];
  act(() => {
    taken = result.current.take();
  });
  expect(taken).toEqual([{ ...bed, preview: "" }]); // the kept draft never grows with pictures
  expect(result.current.tiles).toEqual([]);
  expect(hasUnsent(chat)).toBe(false);
  expect(pictureOf("one")).toBe("data:image/jpeg;base64,abc");
  act(() => setTiles(chat, () => [tileOf(list)]));
  act(() => result.current.giveBack(taken));
  expect(result.current.tiles.map((tile) => tile.name)).toEqual(["Garden bed.jpg", "Budget.csv"]);
  expect(result.current.tiles[0]?.shown).toBe("data:image/jpeg;base64,abc");
  act(() => result.current.giveBack(taken));
  expect(result.current.tiles).toHaveLength(2);
});

it("keeps each chat's things apart", () => {
  const one = renderHook(() => useThings(chat));
  const other = renderHook(() => useThings("hz-other"));
  act(() => setTiles(chat, () => [tileOf(bed)]));
  expect(one.result.current.tiles).toHaveLength(1);
  expect(other.result.current.tiles).toHaveLength(0);
});

it("names the things of a message only when there are some, and knows the same message again", () => {
  expect(thingIds(undefined)).toEqual({});
  expect(thingIds([])).toEqual({});
  expect(thingIds([bed, list])).toEqual({ things: ["one", "two"] });
  expect(sameThings({ things: [bed] }, { things: [bed] })).toBe(true);
  expect(sameThings({ things: [bed] }, {})).toBe(false);
  expect(sameThings({}, {})).toBe(true);
});

it("forgets everything when the person signs out", () => {
  const { result } = renderHook(() => useThings(chat));
  act(() => setTiles(chat, () => [tileOf(bed)]));
  act(() => noteSignIn(false));
  expect(result.current.tiles).toEqual([]);
  expect(pictureOf("one")).toBe("");
  expect(hasUnsent(chat)).toBe(false);
  noteSignIn(true);
});
