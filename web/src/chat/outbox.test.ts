import { expect, it } from "vitest";
import type { DurableComposerState, DurableRequest } from "./durableDraft";
import { isPlain, onceMore, refused, type Standing, type Way, wayOf, without } from "./outbox";

const free: Standing = {
  ...{ read: true, answering: false, stopping: false, flying: false, own: false },
  ...{ failed: false, before: false, held: false, blocked: false },
};

it.each<[string, Partial<Standing>, Way, Way]>([
  // what stands before it, then where words alone go, and words with a file
  ["nothing", {}, "goes", "goes"],
  ["an answer whose state is still being read", { read: false }, "waits", "waits"],
  ["the same, though it looks as if it ran", { read: false, answering: true }, "waits", "waits"],
  ["an answer of this window", { answering: true, own: true }, "joins", "waits"],
  ["an answer of another window", { answering: true }, "joins", "goes"],
  ["an answer that is being stopped", { answering: true, own: true, stopping: true }, "waits", "waits"],
  ["a message of this window without an answer", { own: true }, "waits", "waits"],
  ["a message of another window without an answer", { failed: true }, "waits", "waits"],
  ["words that are still on their way", { before: true }, "waits", "waits"],
  ["such words, into an answer that runs", { before: true, answering: true }, "joins", "waits"],
  ["words held since a Stop", { held: true }, "releases", "releases"],
  ["held words that have been let go", { before: true, held: true }, "waits", "waits"],
  ["words that are just on their way to hz", { flying: true, answering: true }, "waits", "waits"],
  ["an AI that nobody is signed in to", { blocked: true }, "waits", "waits"],
])("knows where a message goes behind %s", (_what, now, words, withFile) => {
  expect(wayOf(true, { ...free, ...now })).toBe(words);
  expect(wayOf(false, { ...free, ...now })).toBe(withFile);
});

it("counts a file, a connector and an @ as something beside the words", () => {
  expect(isPlain({})).toBe(true);
  expect(isPlain({ things: [], pointed: [] })).toBe(true);
  expect(isPlain({ place_first: "known:pubmed" })).toBe(false);
  expect(isPlain({ things: [{ id: "one" }] as DurableRequest["things"] })).toBe(false);
  expect(isPlain({ pointed: [{}] as DurableRequest["pointed"] })).toBe(false);
});

const request = (id: string, minute: number): DurableRequest => ({
  ...{ request_id: id, message: id, at: `2026-12-30T09:0${minute}:00Z` },
});
const state = (...outbox: DurableRequest[]): DurableComposerState => ({
  ...{ text: "", pending: null, agentPending: null, checkInRequest: null, outbox },
});

it("puts one that hz refused back into its place, and another try is the same message", () => {
  const now = state(request("second", 2), request("third", 3));
  const again = refused(now, request("first", 1), "hz is about to restart");
  expect(again.map((each) => each.request_id)).toEqual(["first", "second", "third"]);
  expect(again[0]).toMatchObject({ refused: true, reason: "hz is about to restart" });
  const seen = { seq: 4 };
  expect(onceMore(state(...again), "first", seen)).toEqual([{ ...request("first", 1), seen }, ...(now.outbox ?? [])]);
});

it("leaves nothing behind once the last one has gone", () => {
  expect(without([request("one", 1), request("two", 2)], "one")).toEqual([request("two", 2)]);
  expect(without([request("one", 1)], "one")).toBeUndefined();
  expect(without(undefined, "one")).toBeUndefined();
});
