// A file goes up, or says why not, and one that is refused never holds up the others. hz is a stand-in here; the photos
// themselves are drawn in real browsers (web/e2e/chat-add.mjs), for jsdom has no canvas.
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { ApiError } from "@/api/client";
import * as carry from "./carry";
import * as server from "./server";
import { forgetThings, hasUnsent, setTiles, tileOf, tilesOf } from "./things";
import type { Adding, Thing } from "./types";

const takes: Adding = {
  ...{ pictures: true, pictures_why: "", folders: true, folders_why: "", most_bytes: 1_000_000, most_files: 3 },
  ...{ accept: ["text/plain"], endings: [".txt", "csv"], goes_to: "Claude", machine: "Mac mini" },
};
const kept = (name: string): Thing => ({
  ...{ id: `id-${name}`, kind: "text", name, bytes: 5 },
  ...{ says: "", preview: "", sent: false, here: true, change: false },
});
const text = (name: string, size = 5) => new File(["a".repeat(size)], name, { type: "" });
let chat = "";
let count = 0;

beforeEach(() => {
  forgetThings();
  sessionStorage.clear();
  count += 1;
  chat = `hz-${count}`;
  vi.spyOn(server, "adding").mockResolvedValue(takes);
  vi.spyOn(server, "dropThing").mockResolvedValue({ files: [] });
});
afterEach(() => vi.restoreAllMocks());
const states = () => tilesOf(chat).map((tile) => [tile.name, tile.state, tile.why]);

it("says why a file doesn't go before any of it leaves, and carries the others", async () => {
  const sent = vi.spyOn(server, "sendFile").mockImplementation(async (_chat, name) => kept(name));
  carry.addFiles(chat, [text("Holiday.zip"), text("Empty.txt", 0), text("Long.txt", 1_000_001)]);
  await vi.waitFor(() => expect(tilesOf(chat).every((tile) => tile.state === "refused")).toBe(true));
  expect(states()).toEqual([
    ["Holiday.zip", "refused", "“Holiday.zip” can’t be read here. Photos, PDFs, texts and tables can."],
    ["Empty.txt", "refused", "“Empty.txt” is empty."],
    ["Long.txt", "refused", "“Long.txt” is too big. 1 MB is the most."],
  ]);
  expect(sent).not.toHaveBeenCalled();
  carry.addFiles(chat, [text("BUDGET.CSV")]);
  await vi.waitFor(() => expect(tilesOf(chat).at(-1)).toMatchObject({ name: "BUDGET.CSV", state: "here", part: 1 }));
});

it("shows hz's own sentence, and one of its own when the line is dead", async () => {
  const locked = "“Lease.txt” can't be opened: it is locked with a password.";
  vi.spyOn(server, "sendFile")
    .mockRejectedValueOnce(new ApiError(400, locked))
    .mockRejectedValueOnce(new Error("offline"));
  carry.addFiles(chat, [text("Lease.txt"), text("Note.txt")]);
  await vi.waitFor(() => expect(states().map(([, state]) => state)).toEqual(["refused", "refused"]));
  expect(states().map(([, , why]) => why)).toEqual([
    locked,
    "“Note.txt” didn’t get through. Take it out and add it again.",
  ]);
});

it("sends a file all the same when hz can't say what it takes, and shows what it answers", async () => {
  vi.mocked(server.adding).mockRejectedValue(new ApiError(500, "Internal Server Error"));
  vi.spyOn(server, "sendFile").mockImplementation(async (_chat, name) => kept(name));
  carry.addFiles(chat, [text("Note.txt")]);
  await vi.waitFor(() => expect(states()).toEqual([["Note.txt", "here", undefined]]));
});

it("takes as many as one message holds, and says so once for the rest", async () => {
  vi.spyOn(server, "sendFile").mockImplementation(async (_chat, name) => kept(name));
  carry.addFiles(
    chat,
    ["a.txt", "b.txt", "c.txt", "d.txt", "e.txt"].map((name) => text(name)),
  );
  await vi.waitFor(() => expect(tilesOf(chat).filter((tile) => tile.state === "here")).toHaveLength(3));
  expect(states().filter(([, state]) => state === "refused")).toEqual([
    ["d.txt", "refused", "3 things are the most for one message."],
  ]);
});

it("ends the way up of what is taken out, and tells hz to let go of what it has", async () => {
  let ended = false;
  vi.spyOn(server, "sendFile").mockImplementation(
    (_chat, _name, _file, _part, signal) =>
      new Promise((_resolve, reject) =>
        signal.addEventListener("abort", () => {
          ended = true;
          reject(signal.reason);
        }),
      ),
  );
  carry.addFiles(chat, [text("Slow.txt")]);
  await vi.waitFor(() => expect(server.sendFile).toHaveBeenCalled());
  const [slow] = tilesOf(chat);
  if (!slow) throw new Error("no tile");
  carry.takeOut(chat, slow);
  expect(ended).toBe(true);
  expect(tilesOf(chat)).toEqual([]);
  setTiles(chat, () => [tileOf(kept("Here.txt"))]);
  const [here] = tilesOf(chat);
  if (!here) throw new Error("no tile");
  carry.takeOut(chat, here);
  expect(server.dropThing).toHaveBeenCalledWith(chat, "id-Here.txt");
  expect(hasUnsent(chat)).toBe(false);
});

it("brings back after a reload what was added and not sent, and asks for nothing when there was nothing", async () => {
  const asked = vi.spyOn(server, "unsent").mockResolvedValue([kept("Here.txt")]);
  await carry.bringBack(chat);
  expect(asked).not.toHaveBeenCalled();
  sessionStorage.setItem(`hz.chat.things.${chat}`, "1");
  await carry.bringBack(chat);
  expect(states()).toEqual([["Here.txt", "here", undefined]]);
});

it("gives a folder as it was chosen, and takes it back while it was not sent", async () => {
  const folder = { ...kept("Garden"), id: "f-garden", kind: "folder" as const, files: 3, change: true };
  const gives = vi.spyOn(server, "addFolder").mockResolvedValue(folder);
  await carry.takeFolder(chat, "/Users/mira/Garden", true);
  expect(gives).toHaveBeenCalledWith(chat, "/Users/mira/Garden", true);
  for (const tile of tilesOf(chat)) carry.takeOut(chat, tile);
  expect(server.dropThing).toHaveBeenCalledWith(chat, "f-garden");
  expect(tilesOf(chat)).toEqual([]);
});

it("leaves what an earlier message took along where it is", () => {
  const tile = tileOf({ ...kept("Garden bed.jpg"), sent: true });
  setTiles(chat, () => [tile]);
  carry.takeOut(chat, tile);
  expect(tilesOf(chat)).toEqual([]);
  expect(server.dropThing).not.toHaveBeenCalled();
});
