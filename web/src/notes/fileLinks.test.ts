import { describe, expect, it } from "vitest";
import { fileAt, fileWords, withFiles } from "./fileLinks";
import { linked } from "./links";
import { putIn } from "./PickFile";
import type { FileToLink, NoteFile } from "./queries";

const file = (named: string, path: string) => ({ named, path, how: "here" }) as NoteFile;
const files = [
  file("../../Files/M%C3%BCller%20(1).png", "Müller (1).png"),
  file("Offer.pdf", "Trip/Offer.pdf"),
  file("../../Files/a.md", "a.md"),
];

describe("links from a note to files", () => {
  it("lead to the file hz names, and leave everything else", () => {
    expect(
      withFiles("![[Offer.pdf|300]] [[Offer.pdf|the offer]] [[Nele]] ![x](https://example.org/a.png)", files),
    ).toBe(
      "![Offer.pdf](/heinzel/note-file/1) [the offer](/heinzel/note-file/1) [[Nele]] ![x](https://example.org/a.png)",
    );
  });
  it("are not looked for in code", () => {
    expect(withFiles("`[[Offer.pdf]]`\n```\n[[Offer.pdf]]\n```", files)).toBe(
      "`[[Offer.pdf]]`\n```\n[[Offer.pdf]]\n```",
    );
  });
  it("win over a note of the same name", () => {
    const note = { title: "a", note: "n-1", deleted: null, workspace: "larch", around: "" };
    expect(linked(withFiles("[a](../../Files/a.md) [[a]]", files), [note])).toBe(
      "[a](/heinzel/note-file/2) [a](/heinzel/note/n-1)",
    );
  });
  it("are found again by the address made here, and by no other", () => {
    expect(fileAt("/heinzel/note-file/1", files)).toBe(files[1]);
    for (const href of ["/heinzel/note-file/9", "/heinzel/note-file/x", "/heinzel/note/n-1", undefined])
      expect(fileAt(href, files)).toBeUndefined();
  });
  it("are only their words where there is no list of files", () => {
    expect(fileWords("![Photo.jpg](../../Files/Photo.jpg) [[Trip/Offer.pdf]] [it](Nele.md) [[Nele]]")).toBe(
      "Photo.jpg Offer.pdf [it](Nele.md) [[Nele]]",
    );
  });
});

describe("a file put into the text", () => {
  const picture = { link: "![[a.png]]", picture: true } as FileToLink;
  const offer = { link: "[[Offer.pdf]]", picture: false } as FileToLink;
  it("stands where one was writing, a picture on a line of its own", () => {
    expect(putIn("See .", 4, 4, offer)).toEqual({ text: "See [[Offer.pdf]].", caret: 17 });
    expect(putIn("Look", 4, 4, picture)).toEqual({ text: "Look\n\n![[a.png]]\n\n", caret: 18 });
    expect(putIn("", 0, 0, picture).text).toBe("![[a.png]]\n\n");
  });
});
