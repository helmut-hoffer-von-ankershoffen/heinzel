// Every state a sent message can be in, against everything that can happen to it (ADR 0157). Made up.
import { describe, expect, it } from "vitest";
import type { DurableComposerState } from "@/chat/durableDraft";
import type { DurableRequest } from "@/chat/keptMessages";
import {
  arrivedAtHz,
  beforeSending,
  followed,
  heldBack,
  lost,
  nextStep,
  notBehind,
  refused,
  released,
  reopened,
  type Standing,
  stopped,
  whatCame,
} from "@/chat/outbox";
import orders from "@/chat/yesOrder.vectors.json";

const at = "2026-12-30T09:00:00Z";
const words: DurableRequest = {
  ...{ request_id: "mine", message: "And the kitchen", at, seen: { seq: 2, behind: ["asked"], cards: ["old-card"] } },
};
const free: Standing = {
  ...{ read: true, answering: false, stopping: false, flying: false, own: false },
  ...{ failed: false, before: false, held: false, blocked: false },
};
const row = (id: string, seq: number, more = {}) => ({
  id,
  seq,
  role: "user",
  text: id,
  at,
  status: "completed",
  ...more,
});
const answer = (id: string, seq: number, more = {}) => row(id, seq, { role: "assistant", ...more });
/** Before: an answer they have read, and the message whose answer runs. */
const before = [row("old", 1), answer("a-old", 2), row("asked", 3)];
const record = (head: string | null, ...more: object[]) => {
  const messages = [...before, ...more] as { id: string }[];
  return { messages, queue_head: messages.find((each) => each.id === head) ?? null } as never;
};
const NONE: ReadonlySet<string> = new Set();

type State = "waiting" | "on its way" | "reply lost" | "accepted" | "refused" | "held" | "unseen" | "gone";
const nothing = { text: "", pending: null, agentPending: null, checkInRequest: null };
const put = (state: State, message = words.message): DurableComposerState => {
  const outbox = (more: Partial<DurableRequest>) => ({ ...nothing, outbox: [{ ...words, message, ...more }] });
  const meanwhile = (more: Partial<DurableRequest>) => ({
    ...nothing,
    meanwhile: [{ ...words, message, steers: true, ...more }],
  });
  if (state === "waiting") return outbox({});
  if (state === "on its way") return meanwhile({});
  if (state === "reply lost") return outbox({ steers: true, lost: true });
  if (state === "accepted") return meanwhile({ accepted: true });
  if (state === "refused") return outbox({ steers: true, refused: true });
  if (state === "held") return outbox({ held: true });
  return state === "unseen" ? outbox({ held: true, unseen: true }) : nothing;
};
const stateOf = (now: DurableComposerState): State => {
  const [said, waits] = [now.meanwhile?.[0], now.outbox?.[0]];
  if (said) return said.held ? "held" : said.accepted ? "accepted" : "on its way";
  if (!waits) return "gone";
  if (waits.refused) return "refused";
  if (waits.held) return waits.unseen ? "unseen" : "held";
  return waits.lost ? "reply lost" : "waiting";
};
const flies = (state: State) => (state === "on its way" ? new Set(["mine"]) : NONE);
/** What the chat does with it as soon as it is drawn: it goes, it waits for the person, or nothing happens. */
const drawn = (now: DurableComposerState, rec: never, stands: Partial<Standing>, left = NONE, cards = ["old-card"]) => {
  const [waits] = now.outbox ?? [];
  return waits ? nextStep(waits, { ...free, ...stands }, whatCame(waits, rec, left, cards)) : null;
};

const states: State[] = ["waiting", "on its way", "reply lost", "accepted", "refused", "held", "unseen"];
const events: Record<string, [(now: DurableComposerState, state: State) => DurableComposerState, ...State[]]> = {
  // what happens, then what becomes of one that is: waiting, on its way, reply lost, accepted, refused, held, unseen
  "a Stop": [
    (now) => ({ ...now, outbox: stopped(now), meanwhile: now.meanwhile?.map((each) => ({ ...each, held: true })) }),
    ...(["held", "held", "held", "held", "refused", "held", "unseen"] as State[]),
  ],
  "a reload, or the chat opened again": [
    (now) => reopened(now, [], NONE),
    ...(["unseen", "unseen", "unseen", "accepted", "refused", "unseen", "unseen"] as State[]),
  ],
  "the chat left and opened again while hz is given it": [
    (now, state) => reopened(now, [], flies(state)),
    ...(["unseen", "on its way", "unseen", "accepted", "refused", "unseen", "unseen"] as State[]),
  ],
  "another window took it back, had it answered, or the person signed out": [
    (now, state) => followed(now, "mine", null, flies(state)),
    ...(["gone", "gone", "gone", "gone", "gone", "gone", "gone"] as State[]),
  ],
  "another window gave it to hz": [
    (now, state) =>
      followed(now, "mine", { place: "meanwhile", request: { ...words, accepted: true }, mine: false }, flies(state)),
    // The window that gives it to hz itself hears so from hz.
    ...(["accepted", "on its way", "accepted", "accepted", "accepted", "accepted", "accepted"] as State[]),
  ],
  "another window is giving it to hz": [
    (now, state) =>
      followed(now, "mine", { place: "meanwhile", request: { ...words, steers: true }, mine: false }, flies(state)),
    ...(["unseen", "on its way", "unseen", "unseen", "unseen", "unseen", "unseen"] as State[]),
  ],
  "an answer the person had not seen": [
    (now) => ({ ...now, outbox: heldBack(now, new Set(["mine"])) }),
    ...(["unseen", "on its way", "unseen", "accepted", "refused", "unseen", "unseen"] as State[]),
  ],
  "the record shows it, unanswered": [
    (now, state) => ({ ...now, ...arrivedAtHz(now, record("mine", row("mine", 4)), flies(state)) }),
    ...(["accepted", "on its way", "accepted", "accepted", "accepted", "held", "accepted"] as State[]),
  ],
  "the record shows it with its answer": [
    (now, state) => ({ ...now, ...arrivedAtHz(now, record(null, row("mine", 4), answer("a", 5)), flies(state)) }),
    ...(["gone", "on its way", "gone", "accepted", "gone", "gone", "gone"] as State[]),
  ],
  "the person presses Send now for the group": [
    (now) => ({ ...now, outbox: released(now, { seq: 5 }, [], true) }),
    ...(["waiting", "on its way", "reply lost", "accepted", "refused", "waiting", "waiting"] as State[]),
  ],
  "the person sends something new after a Stop": [
    (now) => ({ ...now, outbox: released(now, { seq: 5 }, [], false) }),
    ...(["waiting", "on its way", "reply lost", "accepted", "refused", "waiting", "unseen"] as State[]),
  ],
};

describe.each(Object.entries(events))("after %s", (_event, [happens, ...then]) => {
  it.each(states.map((state, index) => [state, then[index]] as const))("one that is %s is %s", (state, becomes) => {
    expect(stateOf(happens(put(state), state))).toBe(becomes);
    // Only its own button can release a held confirmation. No group action can do so.
    const separate = (state === "held" || state === "unseen") && becomes === "waiting";
    expect(stateOf(happens(put(state, "Yes"), state))).toBe(separate ? state : becomes);
  });
});

it.each<[string, Partial<Standing>, (string | null)[]]>([
  // what stands before it, then: waiting, on its way, reply lost, accepted, refused, held, unseen
  ["nothing", {}, ["goes", null, "goes", null, "waits", "waits", "waits"]],
  ["an answer that runs", { answering: true, own: true }, ["joins", null, "waits", null, "waits", "waits", "waits"]],
  ["a Stop that is not over", { stopping: true }, ["waits", null, "waits", null, "waits", "waits", "waits"]],
  ["another one on its way", { flying: true }, ["waits", null, "waits", null, "waits", "waits", "waits"]],
  ["words held since a Stop", { held: true }, ["releases", null, "releases", null, "waits", "waits", "waits"]],
])("lets go by itself only what waits for its turn, behind %s", (_what, stands, then) => {
  expect(states.map((state) => drawn(put(state), record("asked"), stands))).toEqual(then);
  expect(states.map((state) => drawn(put(state, "Yes"), record("asked"), stands))).toEqual([
    "holds",
    null,
    "holds",
    null,
    "waits",
    "holds",
    "waits",
  ]);
});

describe("the line between what goes by itself and what waits for the person", () => {
  const came = (rec: never, seen = {}, left = NONE, cards = ["old-card"]) =>
    whatCame({ seen: { seq: 2, behind: ["asked"], cards: ["old-card"], ...seen } }, rec, left, cards);
  it.each<[string, ReturnType<typeof whatCame>, () => ReturnType<typeof whatCame>]>([
    ["nothing has come", null, () => came(record("asked"))],
    ["the answer they sent it behind has come", null, () => came(record(null, answer("a", 4)))],
    ["a card came while that answer ran", null, () => came(record("asked"), {}, NONE, ["old-card", "new"])],
    [
      "their own words were read in it",
      null,
      () => came(record(null, answer("r", 4, { took_in: "x" }), answer("a", 5))),
    ],
    ["one more answer has come", "news", () => came(record(null, answer("a", 4), row("x", 5), answer("b", 6)))],
    ["a job has reported", "news", () => came(record(null, answer("a", 4, { job_run: "run-1" })))],
    ["no answer ran when they sent", "news", () => came(record(null, answer("a", 4)), { behind: [] })],
    ["the answer that came is another one's", "news", () => came(record("asked", answer("a", 4)))],
    ["the one before it was left", "news", () => came(record(null, answer("a", 4)), {}, new Set(["asked"]))],
    ["a card has come and no answer ran", "news", () => came(record(null), { behind: [] }, NONE, ["old-card", "new"])],
    ["a card they knew is still there", null, () => came(record(null), { behind: [] })],
    ["the answer before it was stopped", "stopped", () => came(record(null, answer("a", 4, { ending: "stopped" })))],
    [
      "they sent it after that Stop",
      null,
      () => came(record(null, answer("a", 4, { ending: "stopped" })), { stop: true }),
    ],
  ])("%s: %s", (_what, expected, now) => {
    expect(now()).toBe(expected);
  });

  it.each([
    ...orders,
    "Ja, mach das",
    "Send it",
    "Okay!",
    "👍🏽",
    "I agree",
    "Sounds good",
    "Klingt gut",
    "Ich stimme zu",
    "I approve",
    "That works",
    "Danke, ja",
    "Natürlich",
  ])("a queued %s expects no new offer or card, even from the answer already running", (message) => {
    const queued = { ...words, message };
    const expected = beforeSending(queued);
    expect(nextStep(queued, free, null)).toBe("holds");
    expect(nextStep(queued, { ...free, answering: true }, null)).toBe("holds");
    expect(nextStep({ ...queued, lost: true }, free, null)).toBe("holds");
    expect(nextStep({ ...queued, held: true }, free, null)).toBe("holds");
    expect(whatCame(expected, record("asked"), NONE, ["old-card"])).toBeNull();
    expect(whatCame(expected, record("asked"), NONE, ["old-card", "new"])).toBe("news");
    expect(whatCame(expected, record(null, answer("a", 4)), NONE)).toBe("news");
    expect(whatCame(expected, record(null, answer("a", 4, { ending: "stopped" })), NONE)).toBe("news");
  });

  it("an answer to a message that hz got only later is news to what was sent behind it", () => {
    const [waits] = notBehind({ outbox: [words] }, "asked") ?? [];
    expect(whatCame(waits ?? words, record(null, answer("a", 4)), NONE)).toBe("news");
    expect(whatCame(words, record(null, answer("a", 4)), NONE)).toBeNull();
  });

  it("what is let go together expects the answers of what goes before it, and no others", () => {
    const second = { ...words, request_id: "second", held: true };
    const [, last] = released({ outbox: [{ ...words, held: true }, second] }, { seq: 2 }, ["said"], true) ?? [];
    expect(last?.seen).toEqual({ seq: 2, behind: ["said", "mine"] });
    expect(last).not.toHaveProperty("held");
  });
});

it("another try after hz said no may go into the running answer, one whose reply got lost waits for its end", () => {
  const { steers: _, ...first } = words;
  const now = { ...free, answering: true, own: true };
  const [gone] = lost({}, { ...first, steers: true });
  const [no] = refused({}, { ...first, steers: true }, "busy");
  expect(gone && nextStep(gone, now, null)).toBe("waits");
  expect(gone && nextStep(gone, free, null)).toBe("goes");
  expect(no && nextStep(no, free, null)).toBe("waits");
  expect(no).toMatchObject({ steers: true, reason: "busy" }); // the very same message for hz
});
