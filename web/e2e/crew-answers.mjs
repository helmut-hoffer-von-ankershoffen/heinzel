// What a made-up hz answers about its Heinzels: two talks, the messages between them, and what runs. Shapes as in
// src/crew/types.ts. Times count from now, so every picture shows the same.
export const helmi = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAV";
export const nele = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAW";
export const bruno = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAX";
export const ida = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAY";
const ada = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAZ";
const BIRCH = "ws-0123456789abcdef0123456789abcdef";
export const ago = (seconds) => new Date(Date.now() - seconds * 1000).toISOString();

const NAMES = { [helmi]: "Helmi", [nele]: "Nele", [bruno]: "Bruno", [ida]: "Ida", [ada]: "Ada" };
const LOOKS = {
  [helmi]: { age: "grown", build: "regular", hat: "teal", beard: "medium", accessories: [] },
  [nele]: { age: "young", build: "slim", hat: "green", beard: "none", accessories: ["scarf"] },
  [bruno]: { age: "old", build: "round", hat: "red", beard: "long", accessories: [] },
  [ida]: { age: "grown", build: "slim", hat: "ochre", beard: "none", accessories: ["sunglasses"] },
};
const session = (session_id, activity = "idle") => ({
  session_id,
  name: NAMES[session_id],
  activity,
  appearance: LOOKS[session_id],
  state: "awake",
  last_run_failed: false,
  last_seq: 6,
  queued_runs: 0,
  runs_last_hour: 0,
});

const here = (id) => ({ heinzel: id, name: NAMES[id], workspace: "", workspace_name: "" });
const there = (id) => ({ ...here(id), workspace: BIRCH, workspace_name: "birch" });
let count = 0;
/** One message; `state` for all its readers, or one for each. */
export function written(by, to, text, seconds, more = {}) {
  count += 1;
  const { state = "read", why = "", over = true, answers = null, kind = "message", readAfter = 2 } = more;
  const states = Array.isArray(state) ? state : to.map(() => state);
  return {
    message_id: `msg-${String(count).padStart(32, "0")}`,
    kind,
    by,
    to,
    text,
    at: ago(seconds),
    answers,
    waits: false,
    written_in: "",
    turn: null,
    mark: null,
    chain: { chain_id: "msg-1", step: 1, own_word: true, outside: false },
    reached: to.map((each, index) => ({
      to: each,
      state: states[index],
      at: ago(seconds - readAfter),
      why: states[index] === "read" ? "" : why,
      over,
    })),
  };
}

let seq = 0;
const row = (role, text, seconds, more = {}) => {
  seq += 1;
  return {
    id: `m${seq}`,
    seq,
    role,
    text,
    at: ago(seconds),
    status: "completed",
    origin: role === "user" ? "web-session" : "unknown",
    changed: false,
    problem: "",
    ...(role === "assistant" ? { seconds: 9, steps: 2, turn_id: `t${seq}` } : {}),
    ...more,
  };
};
const run = (title, seconds, more = {}) => ({
  run_id: `run-msg-${seq}`,
  job_id: "messages",
  title,
  meant_for: ago(seconds),
  outcome: "done",
  ...more,
});
const quoted = (from, to, text) => `> **${from} → ${to}**\n> ${text}`;

/** Helmi's chat: one message told, a question to all, an answer from another Mac, one that waits. */
export function helmisTalk(state) {
  if (state === "nothing") return { rows: [], messages: [] };
  const early = "I get up at 6 tomorrow. Please come earlier.";
  const done = "Done. I say good night at 21:30 tomorrow, and at 22:30 again from Sunday on.";
  const one = {
    rows: [
      row("user", "Tell Nele I get up at 6 tomorrow; she should come earlier.", 3600),
      row("assistant", "Nele knows, and comes at 21:30 tomorrow.", 3560),
    ],
    messages: [
      written(here(helmi), [here(nele)], early, 3590),
      written(here(nele), [here(helmi)], done, 3575, { answers: "msg-1" }),
    ],
  };
  if (state === "one") return one;
  const others = [nele, bruno, ida].map(here);
  const plan = "What is planned for tomorrow?";
  return {
    rows: [
      ...one.rows,
      row("user", "Ask them all how they are doing.", 1800),
      row(
        "assistant",
        "All three are well. Nele said good night on time every evening, Bruno reminded you of water eight times yesterday, and Ida waits for Sunday.",
        1760,
      ),
      row("user", "And ask Ada on birch what is planned for tomorrow.", 900),
      row("assistant", "Ada hasn't answered yet: birch is not there now. I'll tell you when the answer comes.", 880),
    ],
    messages: [
      ...one.messages,
      written(here(helmi), others, "How are you doing? One or two sentences are enough.", 1790),
      written(here(bruno), [here(helmi)], "Fine! Eight glasses yesterday, and you drank six of them.", 1782),
      written(here(nele), [here(helmi)], "I'm well. Good night went out at 22:30 every evening this week.", 1778),
      written(here(ida), [here(helmi)], "Nothing to do yet. I ask on Sunday at 18:00 what was good.", 1771),
      written(here(helmi), [there(ada)], plan, 890, {
        state: "not-delivered-yet",
        why: "birch is not there now; it goes there when it is back",
        over: false,
      }),
    ],
  };
}

/** Nele's chat: others wrote to it, so nobody here began these turns. */
export function nelesTalk() {
  const early = "I get up at 6 tomorrow. Please come earlier.";
  const done = "Done. I say good night at 21:30 tomorrow, and at 22:30 again from Sunday on.";
  const how = "How are you doing? One or two sentences are enough.";
  const well = "I'm well. Good night went out at 22:30 every evening this week.";
  return {
    rows: [
      row("user", "Say good night at 22:30, please.", 90_000),
      row("assistant", "I will, every evening at 22:30.", 89_990),
      row("user", "Message from Helmi, 10:32", 3587, { origin: "daemon", job_run: run("Message from Helmi", 3590) }),
      row(
        "assistant",
        `${quoted("Helmi", "Nele", early)}\n\n${quoted("Nele", "Helmi", done)}\n\nTomorrow I come at 21:30, because you get up at 6.`,
        3570,
        {
          job_run: run("Message from Helmi", 3590),
        },
      ),
      row("user", "Message from Helmi, 11:02", 1787, { origin: "daemon", job_run: run("Message from Helmi", 1790) }),
      row(
        "assistant",
        `${quoted("Helmi", "Nele and Bruno", how)}\n\n${quoted("Nele", "Helmi", well)}\n\nHelmi asked how I am. I said that all went well.`,
        1772,
        {
          job_run: run("Message from Helmi", 1790),
        },
      ),
    ],
    messages: [
      written(here(helmi), [here(nele)], early, 3590),
      written(here(nele), [here(helmi)], done, 3575, { answers: "msg-1" }),
      written(here(helmi), [nele, bruno, ida].map(here), how, 1790),
      written(here(nele), [here(helmi)], well, 1778, { answers: "msg-2" }),
      written(
        there(ada),
        [here(nele)],
        "Do you have the list of plants for the balcony? Somebody here wants to order today.",
        40,
        {
          state: "arrived",
          over: false,
        },
      ),
    ],
  };
}

export const command = (id, name, seconds, last, more = {}) => ({
  kind: "command",
  id,
  session_id: helmi,
  heinzel: "Helmi",
  name,
  command: "wc -w *.md",
  folder: "Files",
  state: "running",
  background: true,
  network: false,
  started: ago(seconds),
  until: ago(seconds - 3600),
  ended: null,
  words: "",
  last,
  ...more,
});
const helper = (id, name, seconds, last) =>
  command(id, name, seconds, last, { kind: "helper", command: "", folder: "" });
const HELPERS = [
  helper("h-1", "Look up when the first lunar eclipse of 2027 is", 41, "Searching the web"),
  helper("h-2", "Find out what a Heinzelmännchen is", 39, "Reading a page"),
  helper("h-3", "See what the weather does in Berlin", 38, ""),
];
export const COMMANDS = {
  helpers: HELPERS,
  nothing: [],
  one: [command("c-1", "Count the words in all notes", 192, "  412 Garden/tea.md")],
  many: [
    command("c-1", "Count the words in all notes", 192, "  412 Garden/tea.md"),
    command(
      "c-2",
      "Make the pictures of the balcony smaller, so that all of them fit into one mail",
      45,
      "balcony-17.jpg: 2.4 MB -> 310 KB",
    ),
    command("c-3", "Look for tea in the notes", 4, ""),
  ],
};

const snapshot = (id, rows, head) => ({
  session_id: id,
  heinzel_id: id,
  kind: "heinzel",
  name: NAMES[id],
  state: "awake",
  appearance: LOOKS[id],
  profile_revision: 3,
  has_more: false,
  last_seq: rows.length,
  costs: {
    spent_usd: 0,
    session_max_usd: 5,
    message_max_usd: 1,
    all_month_max_usd: 20,
    jobs_day_max_usd: 1,
    unknown_turns: 0,
  },
  messages: rows,
  queue_head: head,
  schedule: null,
  set_aside: [],
});

const todo = (what, state, more = {}) => ({
  what,
  state,
  why: "",
  waits_for: null,
  waits_on: "",
  since: null,
  said: false,
  ...more,
});
export const TODO = {
  one: [todo("Pack the books", "doing")],
  many: [
    todo("Make a list of the rooms", "done"),
    todo("Pack the books", "doing"),
    todo("Count the boxes", "doing", { waits_for: "command", waits_on: "Count the boxes" }),
    todo("Book the van, and ask whether it may stand in front of the house overnight", "stuck", { why: "no price" }),
    todo("Choose the day", "waiting", { why: "which day suits you" }),
    todo("Buy tape", "open"),
  ],
};

/** hz says since when a message is read; once the turn that read it is over, that is the end of the turn, just after its report. */
const asHzTells = (messages, rows, id) =>
  messages.map((message) => ({
    ...message,
    reached: message.reached.map((one) => {
      const report =
        one.over && one.state === "read" && one.to.heinzel === id
          ? rows.find(({ role, at }) => role === "assistant" && Date.parse(at) >= Date.parse(one.at))
          : undefined;
      return report ? { ...one, at: new Date(Date.parse(report.at) + 12).toISOString() } : one;
    }),
  }));

/** The whole of it. `now` is what a journey changes while it goes on. */
export function crewAnswers(state) {
  const now = {
    asked: [],
    talks: { [helmi]: helmisTalk(state), [nele]: nelesTalk() },
    head: null,
    able: true,
    commands: [...COMMANDS[state]],
    /** Null: an hz that has no such lists. */
    todo: [],
    ended: [],
    stopTakes: 600,
  };
  const talkOf = (id) => now.talks[id] ?? { rows: [], messages: [] };
  const commands = () => ({
    able: now.able,
    why: now.able ? "" : "Heinzels run no commands here.",
    running: now.able ? now.commands : [],
    ended: now.able ? now.ended : [],
  });
  const answers = {
    "/api/heinzel/session": (_, query) =>
      snapshot(query.get("session_id"), talkOf(query.get("session_id")).rows, now.head),
    "/api/heinzel/sessions": () => ({ sessions: [helmi, nele, bruno, ida].map((id) => session(id)) }),
    "/api/heinzel/messages": (_, query) => ({
      messages: asHzTells(
        talkOf(query.get("session_id")).messages,
        talkOf(query.get("session_id")).rows,
        query.get("session_id"),
      ),
      more: false,
      zone: "Europe/Berlin",
    }),
    "/api/heinzel/commands": (_, query) =>
      query.get("session_id") === nele ? { able: now.able, why: "", running: [], ended: [] } : commands(),
    "/api/heinzel/command-stop": async ({ command: id }) => {
      await new Promise((done) => setTimeout(done, now.stopTakes));
      now.ended = [
        ...now.commands
          .filter((one) => one.id === id || !id)
          .map((one) => ({
            ...one,
            state: "stopped",
            ended: ago(0),
            words: "was stopped, after 3 min",
            last: one.kind === "helper" ? "A small helpful spirit from Cologne" : one.last,
          })),
        ...now.ended,
      ];
      now.commands = now.commands.filter((one) => id && one.id !== id);
      return commands();
    },
    "/api/heinzel/chat-turn-state": () =>
      now.head && {
        session_id: helmi,
        request_id: now.head.id,
        status: "unresolved",
        running: true,
        doing: "Asking Nele, Bruno and Ida …",
        step: 1,
        tools: 1,
        seconds: 3,
        stopping: false,
        turn_id: "t99",
      },
    "/api/heinzel/tool-activity": (_, query) => ({ session_id: query.get("session_id"), items: [] }),
    "/api/heinzel/data-rights": (_, query) => ({
      session_id: query.get("session_id"),
      allowed: [],
      asks: [],
      missed: [],
      kept_in: null,
    }),
    "/api/heinzel/todo": (_, query) => now.todo && { session_id: query.get("session_id"), items: now.todo },
    "/api/heinzel/todo-change": ({ session_id, do: what, what: words }) => {
      const to = { tick: "done", untick: "open" }[what];
      if (what === "add") now.todo = [...now.todo, todo(words, "open")];
      else if (what === "strike") now.todo = now.todo.filter((one) => one.what !== words);
      else now.todo = now.todo.map((one) => (one.what === words ? todo(words, to) : one));
      return { session_id, items: now.todo };
    },
    "/api/heinzel/web-searches": (_, query) => ({ session_id: query.get("session_id"), question: null, turns: [] }),
    "/api/heinzel/jobs": (_, query) => ({
      session_id: query.get("session_id"),
      role: "",
      jobs: [],
      access: { may: [] },
      asks: [],
      problem: null,
      zone: "Europe/Berlin",
      home: "/home/ada",
      limit: { usd: 1, spent_usd: 0.03, reached: false, went_on: false },
      service: true,
      readable: [],
      sources: [],
    }),
    "/api/heinzel/level": (_, query) => ({
      session_id: query.get("session_id"),
      level: "auto",
      model: null,
      provider: null,
      profile_revision: 3,
      problem: null,
      limit: null,
      runs_as: null,
    }),
    "/api/system/runner/chat/heinzel-actions": () => [],
  };
  return { answers, now, row, written, here };
}
