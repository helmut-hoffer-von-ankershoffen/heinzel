import { describe, expect, it } from "vitest";
import { linked } from "./links";
import type { NoteLink } from "./queries";

const link = (title: string, note: string | null, deleted: string | null = null): NoteLink => ({
  title,
  note,
  deleted,
  workspace: "larch",
  around: "",
});
const links = [
  link("Nele", "n-1"),
  link("Visit of Nele", "n-2"),
  link("Tea", null),
  link("Old bike", "n-3", "2026-12-20"),
];

describe("links between notes", () => {
  it("lead to the page of the note, whatever way the file has", () => {
    expect(linked("Ask [my sister](Nele.md) about [it](../birch/Visit%20of%20Nele.md).", links)).toBe(
      "Ask [my sister](/heinzel/note/n-1) about [it](/heinzel/note/n-2).",
    );
  });
  it("are understood as another editor writes them", () => {
    expect(linked("[[nele]] and [[Nele|she]]", links)).toBe("[nele](/heinzel/note/n-1) and [she](/heinzel/note/n-1)");
  });
  it("are only words where there is no note", () => {
    expect(linked("[tea](Tea.md), [bike](Old%20bike.md), [[Cake]]", links)).toBe("tea, bike, Cake");
  });
  it("leave every other link as it is", () => {
    const text = "[a page](https://example.org/readme.md) ![x](x.png)";
    expect(linked(text, links)).toBe(text);
  });
  it("do not break off at a way that can't be read", () => {
    expect(linked("[odd](%E0%A4%A.md)", links)).toBe("odd");
  });
});
