// An hz in memory with one Heinzel that changes, for the tests of what then has to look different: every read answers
// with how it is now, every press changes it, and each change is one more entry in its record.
import type { components } from "@/api/schema";
import type { CardDone, HeinzelAsk } from "@/heinzel/jobs/types";
import { dataRights } from "./dataRights";
import { shell } from "./fixtures";
import { sessionId, snapshot } from "./heinzelPage";
import { ask, cardDone, heinzelJobs, unsaid } from "./jobs";

type Schemas = components["schemas"];
type Look = NonNullable<HeinzelAsk["look"]>;
type Itself = NonNullable<NonNullable<HeinzelAsk["other"]>["itself"]>;
type Changes = CardDone["changes"];
type Self = { name: string; appearance: Look; role: string; state: Schemas["SessionSummary"]["state"] };

export const RED: Look = {
  ...unsaid,
  age: "grown",
  build: "regular",
  beard: "short",
  hat: "red",
  shirt: "teal",
  accessories: [],
};
export const BLUE: Look = { ...RED, hat: "blue" };
const AT = "2026-03-04T06:25:00Z";
const CHANGE = "change-1";

/** The card of a talk that had read something from outside: how it would be, for one press. */
const wish = (now: Self, itself: Partial<Itself>): HeinzelAsk =>
  ask({
    session_id: sessionId,
    access: null,
    why: "",
    look: now.appearance,
    other: {
      session_id: sessionId,
      name: now.name,
      job: null,
      job_id: null,
      several: false,
      state: null,
      until: null,
      itself: { name: null, role: null, look: null, was_look: now.appearance, looks: "", ...itself },
      job_is: null,
    },
  });

export function changingHeinzel(begins: Partial<Self> = {}) {
  let now: Self = { name: "Helmi", appearance: RED, role: "", state: "awake", ...begins };
  let before = now;
  let seq = 4;
  let activity: Schemas["SessionSummary"]["activity"] = "idle";
  /** As in hz: each change has a number, and they only grow. */
  let number = 1000;
  let told = number;
  let parts: string[] = [];
  let revision = 1;
  /** The presses on its look and name that it has counted, by their ids. */
  const counted: string[] = [];
  let undone = false;
  let open: HeinzelAsk[] = [];
  /** What came of its cards, as hz keeps it. */
  let done: CardDone[] = [];
  /** What the next answer of its chat, or the next yes on a card of the chat, does to it. */
  let next: Partial<Self> = {};
  let card: object | null = null;
  const messages: object[] = [
    { id: "m1", seq: 1, role: "user", text: "make it blue", status: "completed", at: AT, origin: "web-session" },
    { id: "m2", seq: 2, role: "assistant", text: "One press.", status: "completed", at: AT, turn_id: "t1" },
  ];
  const change = (what: Partial<Self>) => {
    before = now;
    now = { ...now, ...what };
    seq += 1;
    revision += 1;
    tell("self", "changes");
  };
  /** Something about it changed, and hz will tell it: which parts, as `_news_parts.py` has them. */
  const tell = (...about: string[]) => {
    number += 1;
    parts = [...new Set([...parts, ...about])];
  };
  const session = () => ({
    ...snapshot,
    name: now.name,
    appearance: now.appearance,
    state: now.state,
    last_seq: seq,
    profile_revision: revision,
    schedule: null,
    messages: [...messages],
  });
  const chat = () => ({
    id: "0123456789abcdef",
    personal_session_id: sessionId,
    context: { kind: "heinzel", ref: sessionId },
    actions: card ? [card] : [],
    messages: [],
  });
  const row = (): Schemas["SessionSummary"] => ({
    session_id: sessionId,
    name: now.name,
    appearance: now.appearance,
    state: now.state,
    last_seq: seq,
    updated_at: AT,
    waiting_count: open.length,
    runs_last_hour: 0,
    queued_runs: 0,
    last_run_failed: false,
    activity,
    mood: null,
  });
  const jobs = (more: object = {}) => ({
    ...heinzelJobs({ session_id: sessionId, role: now.role, asks: open, done }),
    ...more,
  });
  const changes = () => ({
    session_id: sessionId,
    changes:
      revision === 1
        ? []
        : [
            {
              change_id: CHANGE,
              at: AT,
              by: "person",
              asked: true,
              after_reading: false,
              why: "",
              turn_id: null,
              kind: "changed",
              job_id: null,
              entry_id: null,
              title: "",
              through: "",
              line: "Another look",
              parts: [],
              undoes: [],
              undone,
              undo: undone ? null : { also: [], result: [] },
              no_undo: "",
            },
          ],
    elsewhere: [],
    offered: [],
    more: false,
  });
  const news = (since: number, about = parts) => ({
    number,
    all: false,
    shared: [],
    heinzels:
      since >= number
        ? []
        : [
            {
              number,
              parts: about,
              now: row(),
              profile_revision: revision,
              intelligence: { level: "auto", provider: null, model: null },
              role: now.role,
              tags: [],
              asks: open.map((one) => one.ask_id),
              presses: [...counted],
            },
          ],
  });
  const answers: Record<string, unknown> = {
    ...shell,
    ...dataRights(sessionId),
    "/api/system/runner/chat/heinzel-actions": () => (card ? [chat()] : []),
    "/api/system/runner/chat/confirm": () => {
      change(next);
      card = { ...card, status: "done" };
      return chat();
    },
    "/api/heinzel/chat": async (request: Request) => {
      const { request_id, message } = (await request.json()) as { request_id: string; message: string };
      messages.push({ id: request_id, seq: 3, role: "user", text: message, status: "completed", at: AT });
      return { session_id: sessionId, request_id, inbox_position: 3 };
    },
    "/api/heinzel/answer-chat": async (request: Request) => {
      const { request_id } = (await request.json()) as { request_id: string };
      change(next);
      const message = {
        id: "m4",
        seq: 4,
        role: "assistant",
        text: "Done.",
        status: "completed",
        at: AT,
        turn_id: "t2",
      };
      messages.push(message);
      return { session_id: sessionId, request_id, message };
    },
    "/api/heinzel/news": (request: Request) => news(Number(new URL(request.url).searchParams.get("since"))),
    "/api/heinzel/session": session,
    "/api/heinzel/sessions": () => ({ sessions: [row()] }),
    "/api/heinzel/jobs": () => jobs(),
    "/api/heinzel/changes": changes,
    "/api/heinzel/own-schedule": { session_id: sessionId, entries: [], today: 0, a_day: 48 },
    "/api/heinzel/answer-ask": async (request: Request) => {
      const { yes } = (await request.json()) as { yes: boolean };
      const itself = open[0]?.other?.itself;
      open = [];
      const answered = { turn_id: "t1", session_id: sessionId };
      done = [cardDone({ ...answered, name: now.name, look: now.appearance, yes: false, did: "nothing", says: "" })];
      if (!yes || !itself) return jobs();
      change({
        ...(itself.look && { appearance: itself.look }),
        ...(itself.name && { name: itself.name }),
        ...(itself.role && { role: itself.role }),
      });
      const { name, appearance: look } = now;
      done = [cardDone({ ...answered, name, look, says: "another look", changes: changes().changes as Changes })];
      return jobs({ changed: { session_id: sessionId, name: now.name, changes: [CHANGE], retired: false } });
    },
    "/api/heinzel/undo-change": () => {
      change(before);
      undone = true;
      done = done.map((one) => ({ ...one, stands: "undone", changes: changes().changes as Changes }));
      return changes();
    },
    "/api/heinzel/undo-offered": () => {
      change(before);
      return changes();
    },
    "/api/heinzel/profile": async (request: Request) => {
      const { name, appearance, parts, request_id } = (await request.json()) as Self & {
        parts: string[];
        request_id: string;
      };
      const worn = Object.fromEntries(Object.entries(appearance).filter(([part]) => parts.includes(part)));
      counted.push(request_id);
      change({ name: parts.includes("name") ? name : now.name, appearance: { ...now.appearance, ...worn } });
      return session();
    },
    "/api/heinzel/set-role": async (request: Request) => {
      change({ role: ((await request.json()) as Self).role });
      return jobs();
    },
    "/api/heinzel/retire": () => {
      change({ state: "retired" });
      return session();
    },
    "/api/heinzel/restore": () => {
      change({ state: "awake" });
      return session();
    },
  };
  return {
    answers,
    /** A change of the CLI, of the phone, of another Heinzel: no press in this window. */
    change,
    session,
    row,
    /** What it does now: one more entry in its record, and nothing about it changed. */
    does: (now_: typeof activity) => {
      activity = now_;
      seq += 1;
      tell("self", "chat");
    },
    tell,
    news,
    /** For `mockApi`: an hz that numbers its answers. */
    number: () => number,
    /** What the stream says now to every window: all that changed since it last said something. */
    stream: () => {
      const [since, about] = [told, parts];
      [told, parts] = [number, []];
      window.dispatchEvent(new CustomEvent("hz:heinzels", { detail: { news: news(since, about), since } }));
    },
    /** What the next answer of its chat does to it, as "wear a green hat" does. */
    willChange: (what: Partial<Self>) => {
      next = what;
    },
    /** A card in the chat for an operation of hz, whose yes does that. */
    card: (what: Partial<Self>) => {
      next = what;
      card = {
        id: "a1",
        tool: "tracker_file",
        module: "tracker",
        operation: "file",
        status: "pending",
        command: "hz tracker file",
        does: "file a work item in your tracker, in your name",
        more: "",
        values: [{ name: "Title", value: "Export stops", own: false }],
        arguments: { title: "Export stops" },
      };
    },
    /** The talk puts a card there that would change it. */
    ask: (itself: Partial<Itself>) => {
      open = [wish(now, itself)];
    },
  };
}
