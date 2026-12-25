import { afterEach, expect, it, vi } from "vitest";
import { FIXTURES, NAMES } from "./fixtures";
import {
  afterText,
  attentionHost,
  cardLabel,
  eventLink,
  groupGuests,
  guestLine,
  meetingsInterval,
  normalise,
  thenLabel,
} from "./meetings";

afterEach(() => vi.unstubAllGlobals());

const cards = (name: string) => normalise(FIXTURES[name] as never);
const at = (name: string) => Date.parse(cards(name).now);

it("reads every shared fixture", () => {
  expect(NAMES).toEqual([
    "asked-before-next",
    "asked-same-title",
    "ended-extend",
    "ended-follow-up",
    "ended-old-read",
    "next",
    "nothing",
    "now-late-then-back-to-back",
    "now-on-time-then",
    "now-overlap",
    "old-connector",
    "private-event",
    "problem",
  ]);
});

it("labels the first card from the server's decision and the clock", () => {
  const late = cards("now-late-then-back-to-back");
  expect(cardLabel(late.first as never, at("now-late-then-back-to-back"), late)).toEqual({
    text: "Now \u00b7 Started 3 min ago \u00b7 you are late",
    tone: "warn",
  });
  const ontime = cards("now-on-time-then");
  expect(cardLabel(ontime.first as never, at("now-on-time-then"), ontime).text).toMatch(/^Now \u00b7 \d+ min left$/);
  const ended = cards("ended-extend");
  expect(cardLabel(ended.first as never, at("ended-extend"), ended).text).toBe("Ended \u00b7 2 min ago");
  const next = cards("next");
  expect(cardLabel(next.first as never, at("next"), next).text).toBe("Next \u00b7 in 40 min");
});

it("says Started, not late, while the countdown is off", () => {
  const late = cards("now-late-then-back-to-back");
  const off = { ...late, countdown: null, first: { ...(late.first as never as object), late: false, can: [] } };
  expect(cardLabel(off.first as never, at("now-late-then-back-to-back"), off as never).text).toBe(
    "Now \u00b7 Started 3 min ago",
  );
});

it("labels the second card by its relation to the first", () => {
  const back = cards("now-late-then-back-to-back");
  expect(thenLabel(back.then as never, back.first, at("now-late-then-back-to-back"), back)).toEqual({
    text: "Then \u00b7 right after this",
    tone: "warn",
  });
  const overlap = cards("now-overlap");
  const label = thenLabel(overlap.then as never, overlap.first, at("now-overlap"), overlap);
  expect(label.text).toMatch(/^Then \u00b7 starts in \d+ min, while this one runs$/);
  expect(label.tone).toBe("warn");
  const plain = cards("now-on-time-then");
  expect(thenLabel(plain.then as never, plain.first, at("now-on-time-then"), plain).text).toMatch(
    /^Then \u00b7 \d\d:\d\d \u00b7 in /,
  );
  // Not today: the day has the time with it already, so it stands there once.
  const start = Date.parse(plain.then?.event.start ?? "");
  const day = 24 * 3_600_000;
  expect(thenLabel(plain.then as never, plain.first, start - day, plain).text).toMatch(
    /^Then \u00b7 tomorrow \d\d:\d\d$/,
  );
  expect(thenLabel(plain.then as never, plain.first, start - 3 * day, plain).text.match(/\d\d:\d\d/g)).toHaveLength(1);
});

it("tells the guests in one line and groups a picked meeting by answer", () => {
  const late = cards("now-late-then-back-to-back");
  expect(guestLine(late.first?.guests as never)).toBe("6 guests \u00b7 3 accepted \u00b7 1 declined");
  const grouped = groupGuests({
    ...(late.first?.event as object),
    attendees: [
      { name: "A", email: "a@x.test", response: "accepted" },
      { name: "A again", email: "A@x.test", response: "declined" },
      { name: "B", email: "b@x.test", response: "pending" },
    ],
  } as never);
  expect(grouped).toMatchObject({ accepted: ["A"], pending: ["B"], declined: [] });
  expect(groupGuests({ ...(late.first?.event as object), attendees: [{ name: "C" }] } as never).unknown).toEqual(["C"]);
});

it("links to the event's own page, else today's day, and only over https", () => {
  const next = cards("next");
  expect(eventLink(next.first, next)).toBe(next.first?.event.url);
  const bare = {
    ...next,
    first: { ...(next.first as never as object), event: { ...(next.first?.event as object), url: null } },
  };
  expect(eventLink(bare.first as never, bare as never)).toBe(next.web_today);
  const plain = { ...bare, web_today: "http://calendar.example.com/day" };
  expect(eventLink(plain.first as never, plain as never)).toBeNull();
});

it("asks again every 10 s within 15 minutes of a start or end, else every 30 s", () => {
  const late = cards("now-late-then-back-to-back");
  expect(meetingsInterval(late, at("now-late-then-back-to-back"))).toBe(10_000);
  expect(meetingsInterval(late, at("now-late-then-back-to-back") - 5 * 3_600_000)).toBe(30_000);
  expect(meetingsInterval(undefined)).toBe(30_000);
});

it("finds the app's attention handler, and none in a browser tab", () => {
  expect(attentionHost()).toBeNull();
  const handler = { postMessage: vi.fn() };
  vi.stubGlobal("webkit", { messageHandlers: { heinzelAttention: handler } });
  expect(attentionHost()).toBe(handler);
});

it("says how old it is what comes after a meeting, also that nothing does", () => {
  const start = Date.UTC(2026, 11, 22, 11) / 1000;
  const later = { kind: "later" as const, title: "Review", start, end: start + 1800 };
  expect(afterText(later, "UTC")).toBe("Free until 11:00.");
  expect(afterText({ ...later, as_of: "08:00" }, "UTC")).toBe("Free until 11:00. (as of 08:00)");
  expect(afterText({ kind: "last", as_of: "08:00" }, "UTC")).toBe("The last one today. (as of 08:00)");
});
