import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { afterEach, expect, it, vi } from "vitest";
import { api } from "@/api/client";
import { Prose } from "@/components/Prose";
import { withFiles } from "./fileLinks";
import { NoteEditor } from "./NoteEditor";
import { FILE_PARTS, NoteFiles } from "./NoteFiles";
import type { Note, NoteFile } from "./queries";

const file = (more: Partial<NoteFile>) =>
  ({
    named: "a.png",
    path: "a.png",
    how: "here",
    picture: true,
    size: 2000,
    changed: "2026-12-20T10:00:00Z",
    ...more,
  }) as NoteFile;
const show = (text: string, files: NoteFile[], marked = false) =>
  render(
    <QueryClientProvider client={new QueryClient()}>
      <MemoryRouter>
        <NoteFiles files={files} place="birch" marked={marked}>
          <Prose small={marked} own={FILE_PARTS}>
            {withFiles(text, files)}
          </Prose>
        </NoteFiles>
      </MemoryRouter>
    </QueryClientProvider>,
  );
const seen = { id: "a.png", name: "a.png", page: 1, pages: 1, picture: "QUJD", width: 8, height: 8, text: "" };
const answer = (data: unknown) => ({ data, response: new Response() }) as never;

afterEach(() => vi.restoreAllMocks());

it.each([false, true])("shows a picture in the note, also in one with a stranger's words (%s)", async (marked) => {
  const get = vi.spyOn(api, "GET").mockResolvedValue(answer(seen));
  show("![[a.png]]", [file({})], marked);
  expect(await screen.findByRole("img", { name: "a.png" })).toHaveAttribute("src", "data:image/jpeg;base64,QUJD");
  await userEvent.click(screen.getByRole("button", { name: "Look at a.png" }));
  expect(await screen.findByRole("dialog", { name: "a.png" })).toBeVisible();
  expect(new Set(get.mock.calls.map((call: unknown[]) => call[0]))).toEqual(new Set(["/heinzel/note-file"]));
});

it("shows any other file by its name, and asks for nothing before a press", () => {
  const get = vi.spyOn(api, "GET");
  show("[[Offer.pdf|the offer]]", [file({ named: "Offer.pdf", path: "Trip/Offer.pdf", picture: false })]);
  expect(screen.getByRole("button", { name: "Look at the offer, Offer.pdf" })).toHaveTextContent("the offer");
  expect(get).not.toHaveBeenCalled();
});

it.each<[Partial<NoteFile>, string]>([
  [{ how: "several", others: ["x/a.png", "y/a.png"] }, "Several files have this name: x/a.png, y/a.png."],
  [{ how: "cloud" }, "It is only in iCloud."],
  [{ how: "deleted", back: 4 }, "It was deleted."],
  [{ how: "gone" }, "It is no longer here, and hz can't bring it back."],
  [{ how: "missing" }, "There is no such file in Files."],
  [{ how: "elsewhere" }, "It is on birch."],
])("says how a file is that can't be opened, and never asks for it: %o", (how, words) => {
  const get = vi.spyOn(api, "GET");
  show("![[a.png]]", [file(how)]);
  expect(screen.getByText(new RegExp(words.replaceAll(".", "\\.")))).toBeVisible();
  expect(screen.queryByRole("button", { name: /Look at/ })).toBeNull();
  expect(screen.queryAllByRole("button", { name: "Bring back a.png" })).toHaveLength(how.back ? 1 : 0);
  expect(get).not.toHaveBeenCalled();
});

it("says that a file has another name now", () => {
  show("[[Offer.pdf]]", [file({ named: "Offer.pdf", path: "May.pdf", renamed: true, picture: false })]);
  expect(screen.getByText(/is called May\.pdf now/)).toBeVisible();
});

it.each<[string, number | null, string]>([
  ["at the end when nobody has clicked in the text", null, "One.\nTwo.[[Offer.pdf]]"],
  ["where the person put the caret", 4, "One.[[Offer.pdf]]\nTwo."],
  ["at the very top when the person went there", 0, "[[Offer.pdf]]One.\nTwo."],
])("puts a file into a note %s", async (_, caret, text) => {
  const offer = { path: "Offer.pdf", name: "Offer.pdf", folder: "", link: "[[Offer.pdf]]", picture: false };
  vi.spyOn(api, "GET").mockResolvedValue(answer({ files: [offer], more: false }));
  const note = { row: { note: "n-1", title: "Bo", tags: [] }, text: "One.\nTwo.", version: "v" } as unknown as Note;
  render(
    <QueryClientProvider client={new QueryClient()}>
      <NoteEditor note={note} onDone={() => {}} />
    </QueryClientProvider>,
  );
  const field = screen.getByRole<HTMLTextAreaElement>("textbox", { name: "Text" });
  if (caret !== null) field.setSelectionRange(caret, caret);
  await userEvent.click(screen.getByRole("button", { name: "Put a file in" }));
  await userEvent.click(await screen.findByRole("button", { name: /Offer\.pdf/ }));
  expect(field).toHaveValue(text);
  expect(field.selectionStart).toBe(text.indexOf("]]") + 2);
});

it.each([false, true])("never loads a picture from the web (%s)", (marked) => {
  const { container } = show("![x](https://example.org/a.png)", [], marked);
  expect(container.querySelector("img")).toBeNull();
});
