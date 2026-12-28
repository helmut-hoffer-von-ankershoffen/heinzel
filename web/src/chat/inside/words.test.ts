// What the panel says in words: what it does now, small money, and how full the room is.
import { expect, it } from "vitest";
import { doesNow, doingWords } from "./doing";
import { cents, dollars, howLong } from "./money";
import {
  firstWords,
  itemName,
  kilo,
  leftAfter,
  moreRoom,
  needsYou,
  nextCost,
  oneNumber,
  pages,
  type Room,
  roomWords,
  share,
  summaryLines,
  waitingSize,
  withGrowing,
} from "./room";
import { liveRoom } from "./useRoom";

it.each([
  ["Show your calendar", "Looks at your calendar"],
  ["Look for a tool", "Looks for a tool"],
  ["Unknown thing", "Unknown thing"],
  ["constructor", "constructor"],
])("says %s as somebody beside it would", (title, says) => {
  expect(doesNow(title)).toBe(says);
});

it("says what a running answer does", () => {
  const work = { turn: "t", began: 0, step: 1, title: "Read a letter", writes: false, writing: false };
  expect(doingWords(null)).toBe("Thinks");
  expect(doingWords(work as never)).toBe("Reads a letter");
  expect(doingWords({ ...work, writing: true } as never)).toBe("Writes the answer");
  expect(doingWords(work as never, true)).toBe("Stopping…");
});

it("says small money and time as people do", () => {
  expect([0.001, 0.01, 0.234, 1.3].map(cents)).toEqual(["less than 1 cent", "1 cent", "23 cents", "$1.30"]);
  expect([20, 0.5].map(dollars)).toEqual(["$20", "$0.50"]);
  expect([1, 12, 60, 180, 4800].map(howLong)).toEqual([
    "1 second",
    "12 seconds",
    "1 minute",
    "3 minutes",
    "1 h 20 min",
  ]);
});

it("says a size in pages, with two digits at most", () => {
  expect([40, 400, 700, 8300, 91_000, 1_000_000].map(pages)).toEqual([
    "a few lines",
    "half a page",
    "about 1 page",
    "about 12 pages",
    "about 130 pages",
    "about 1,400 pages",
  ]);
});

const room = { used: 68_000, limit: 200_000, next_usd: 0.004, next_usd_cold: 0.02, cached_until: null } as Room;

it("says tokens and shares as they are read at a glance", () => {
  expect([0, 640, 9400, 30_000, 268_700, 999_990, 1_200_000].map(kilo)).toEqual([
    ...["0", "640", "9.4K", "30K", "268.7K", "1M", "1.2M"],
  ]);
  expect([0, 300, 2000, 30_000].map((tokens) => share(tokens, 200_000))).toEqual(["0 %", "<1 %", "1 %", "15 %"]);
  expect(share(300, null)).toBe("–");
});

it("adds up what is only fetched when needed, and never guesses a size", () => {
  const waiting = (...sizes: (number | null)[]) => sizes.map((waits) => ({ waits }) as never);
  expect(waitingSize({ waiting: waiting(13_000, 2000), waiting_more: 0 })).toBe("15K");
  expect(waitingSize({ waiting: waiting(13_000, null), waiting_more: 0 })).toBe("13K+");
  expect(waitingSize({ waiting: waiting(null), waiting_more: 0 })).toBe("");
});

const part = (kind: string, tokens: number) => ({ kind, tokens, items: [], more: 0 }) as never;

it("counts what a growing answer took to that answer, so that the parts are the whole", () => {
  const parts = [part("talk", 4000), part("rules", 6000), part("work", 500), part("free", 189_500)];
  const now = withGrowing({ ...room, used: 12_500, parts });
  expect(now.parts.filter(({ kind }) => kind !== "free").map(({ kind, tokens }) => [kind, tokens])).toEqual([
    ["talk", 4000],
    ["rules", 6000],
    ["work", 2500],
  ]);
});

it("says the count of its AI while that holds, and else what follows from it", () => {
  const parts = [part("talk", 5000), part("rules", 5000), part("reserve", 16_000), part("free", 174_000)];
  const now = { ...room, answering: false, used: 10_000, parts };
  const exact = oneNumber({ ...now, counted: 10_400 });
  expect([exact.exact, exact.used, ...exact.parts.map(({ tokens }) => tokens)]).toEqual([
    ...[true, 10_400, 5200, 5200, 16_000, 173_600],
  ]);
  // Its tools had brought 40,000 that are gone now.
  expect(oneNumber({ ...now, counted: 50_000 })).toMatchObject({ exact: false, used: 10_000 });
  expect(oneNumber({ ...now, counted: null }).exact).toBe(false);
});

it("names only what makes room here", () => {
  const says = (...kinds: string[]) => moreRoom({ parts: kinds.map((kind) => part(kind, 10)), can_sum_up: false });
  expect(says("files", "connectors")).toBe("room.how.both");
  expect(says("connectors")).toBe("room.how.connectors");
  expect(says("talk")).toBeNull();
});

it("says one number about the room, and only what a person can mend with a colour", () => {
  const says = (questions_left: number | null, more: object = {}) =>
    roomWords("Helmi", { ...room, questions_left, ...more });
  expect([26, 1, 0, null].map((left) => says(left))).toEqual([
    "Room for about 26 more questions",
    "Room for about 1 more question",
    "Helmi makes room with the next question",
    "Room for more questions",
  ]);
  expect(says(26, { used: 170_000 })).toBe("Little room is left");
  expect([{ ...room, used: 170_000 }, room, { ...room, limit: null }].map(needsYou)).toEqual([true, false, false]);
});

it("counts the questions that still fit while the talk grows", () => {
  const now = { ...room, questions_left: 20, talk: 4000, talk_room: 14_000 };
  expect([0, 2500, 10_000, 90_000].map((grown) => leftAfter(now, grown))).toEqual([20, 15, 0, 0]);
  expect(leftAfter({ ...now, questions_left: null }, 100)).toBeNull();
});

it("reads a summary as its lines", () => {
  expect(summaryLines("- Plums on Fridays\n\n– The bus leaves at 8:15\nNo nuts")).toEqual([
    "Plums on Fridays",
    "The bus leaves at 8:15",
    "No nuts",
  ]);
});

it("counts the next question by what the AI still has at hand", () => {
  const until = (ms: number) => new Date(1_000_000 + ms).toISOString();
  expect(nextCost({ ...room, cached_until: until(5000) }, 1_000_000)).toBe(0.004);
  expect(nextCost({ ...room, cached_until: until(-5000) }, 1_000_000)).toBe(0.02);
  expect(nextCost({ ...room, next_usd_cold: null }, 1_000_000)).toBe(0.004);
});

it("calls a message by its first words and everything else by its own name", () => {
  const item = { id: "m1", name: null, tokens: 1, tools: null, on_demand: false, can: null };
  const text = (id: string) => (id === "m1" ? "Plums and yeast" : "");
  expect(itemName({ ...item, what: "its" }, "Helmi", text)).toBe("Helmi: “Plums and yeast”");
  expect(itemName({ ...item, what: "yours" }, "Helmi", text)).toBe("You: “Plums and yeast”");
  expect(itemName({ ...item, what: "yours", id: "m9" }, "Helmi", text)).toBe("A message of yours");
  expect(itemName({ ...item, what: "plugin", name: "heinzel-weather" }, "Helmi", text)).toBe("Weather");
  expect(itemName({ ...item, what: "file", name: "Offer.pdf" }, "Helmi", text)).toBe("Offer.pdf");
});

it("takes only whole numbers of the room from an answer that runs", () => {
  expect(liveRoom({ event: "context", data: { turn: "t", used: 12, limit: 200 } })).toEqual({ used: 12, limit: 200 });
  expect(liveRoom({ event: "context", data: { used: 12, limit: null } })).toEqual({ used: 12, limit: null });
  expect(liveRoom({ event: "context", data: { used: "12" } })).toBeNull();
  expect(liveRoom({ event: "text", data: { used: 12 } })).toBeNull();
});

it("names a message by its words, without the signs of Markdown", () => {
  expect(firstWords("Noted: [Washing](/heinzel/note/n-1).\n\nI **tell** you.")).toBe("Noted: Washing. I tell you.");
  expect(firstWords("plum ".repeat(40))).toMatch(/plum…$/);
});

it("tells what it sensed apart by the message it stood beside", () => {
  const sensed = { what: "around", id: "m1", name: null } as never;
  expect(itemName(sensed, "Helmi", () => "Plums?")).toBe("Beside “Plums?”");
  expect(itemName(sensed, "Helmi", () => "")).toBe("Time, weather, its Mac and how it is");
});
