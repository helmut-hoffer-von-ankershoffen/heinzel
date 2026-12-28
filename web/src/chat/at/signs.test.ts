// Signs keep their place while the text around them changes, and only what was chosen from the list is one.
import { describe, expect, it } from "vitest";
import { givenBack } from "../durableDraft";
import { moved, pointedIn, type Sign, signsOf, standing, wordAt } from "./signs";

const sign = (name: string, start: number): Sign => ({ ref: `space:${name}`, kind: "file", name, start });
const offer = sign("offer.pdf", 5);
const text = "Read @offer.pdf now";

describe("the text around a sign", () => {
  it("moves the signs behind a change and keeps those before it", () => {
    expect(moved(text, `Please ${text}`, [offer])).toEqual([{ ...offer, start: 12 }]);
    expect(moved(text, `${text}!`, [offer])).toEqual([offer]);
    expect(moved(text, "@offer.pdf now", [offer])).toEqual([{ ...offer, start: 0 }]);
  });
  it("lets a sign go that was cut into, and one whose text was taken away", () => {
    expect(moved(text, "Read @offerpdf now", [offer])).toEqual([]);
    expect(moved(text, "Read  now", [offer])).toEqual([]);
    expect(moved(text, "", [offer])).toEqual([]);
  });
  it("keeps the right one of two that are the same", () => {
    const two = [sign("a", 0), sign("a", 3)];
    expect(moved("@a @a", "@a ", two)).toEqual([two[0]]);
    expect(moved("@a @a", "@a @a @a", two)).toHaveLength(2);
  });
});

describe("where the list opens", () => {
  it("opens at the beginning and after a blank, and not in an address or in a sign", () => {
    expect(wordAt("@off", 4, [])).toEqual({ at: 0, words: "off" });
    expect(wordAt("Read @", 6, [])).toEqual({ at: 5, words: "" });
    expect(wordAt("(@my off", 8, [])).toEqual({ at: 1, words: "my off" });
    expect(wordAt("ada@example.com", 9, [])).toBeNull();
    expect(wordAt("@ 5 pm", 6, [])).toBeNull();
    expect(wordAt("@a\nb", 4, [])).toBeNull();
    expect(wordAt(text, 15, [offer])).toBeNull();
  });
});

describe("what goes along with the message", () => {
  it("counts characters as hz does, and comes back to the same place", () => {
    const tree = "🌳🌳 @offer.pdf";
    const { pointed } = pointedIn(tree, [sign("offer.pdf", 5)]);
    expect(pointed).toEqual([{ ref: "space:offer.pdf", kind: "file", name: "offer.pdf", at: 3 }]);
    expect(signsOf(tree, pointed)).toEqual([sign("offer.pdf", 5)]);
  });
  it("says nothing of a name nobody chose", () => {
    expect(pointedIn(text, [])).toEqual({});
    expect(pointedIn("Read it", [offer])).toEqual({});
  });
  it("leaves out what no longer stands there", () => {
    expect(standing("Read @other.pdf", [offer])).toEqual([]);
  });
  it("puts a message hz never got above the draft, with the signs of both", () => {
    const state = { text: "@b", signs: [sign("b", 0)], agentPending: null, checkInRequest: null };
    const pending = {
      request_id: "r",
      message: "@a",
      pointed: [{ ref: "space:a", kind: "file" as const, name: "a", at: 0 }],
    };
    expect(givenBack({ ...state, pending }, pending)).toEqual({
      pending: null,
      text: "@a\n\n@b",
      signs: [sign("a", 0), sign("b", 4)],
    });
  });
});
