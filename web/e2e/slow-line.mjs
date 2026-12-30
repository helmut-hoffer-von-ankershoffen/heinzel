// Words sent over a slow line (bead dyj2h): each leaves the field with the press, stands in the talk and says that it
// waits; what is typed on stays in the field; hz gets every message once and in its order. One window and two, with a
// file, over a reload, after a Stop, when something new has come and when hz refuses. The real chat with a stand-in for hz that answers every call
// 0, 300 or 1000 ms late. The moments that matter are held by gates the walk opens, so none depends on who is faster.
// argv: which, such as `webkit-390` or `chromium-1280`, with commas between; both when nothing is said.
// HZ_SLOW_LINE_PICTURES: a folder for pictures; HZ_SLOW_LINE_WALK: one walk by its name.
import assert from "node:assert/strict";
import { mkdirSync } from "node:fs";
import { chromium, webkit } from "playwright-core";
import { scaled } from "./timing.mjs";
import { until } from "./until.mjs";
import { journeyServer } from "./vite-server.mjs";

const which = (process.argv[2] ?? "webkit-390,chromium-1280").split(",");
const pictures = process.env.HZ_SLOW_LINE_PICTURES;
const onlyWalk = process.env.HZ_SLOW_LINE_WALK;
if (pictures) mkdirSync(pictures, { recursive: true });
const DELAYS = [0, 300, 1000];
const pip = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAV";
const waits = { timeout: scaled(20_000) };

/** Something that is held until the walk lets it go. */
function gate() {
  let open = () => {};
  const passed = new Promise((done) => {
    open = done;
  });
  return { passed, open };
}

/** One hz for every window of a walk: a record, one answer at a time, and each call `late` ms late. */
function stand(late) {
  const now = {
    messages: [],
    /** What hz got, each try of it. */
    got: [],
    /** The messages whose answer was asked for, in this order. */
    asked: [],
    things: new Map(),
    running: null,
    stopped: false,
    /** While set, these calls get no answer: how a turn stands, and what a Stop came to. */
    state: null,
    stop: null,
    /** hz takes no words for a running answer. */
    refuses: false,
    wake: gate(),
  };
  const at = () => new Date().toISOString();
  const add = (row) => {
    const whole = { ...{ seq: now.messages.length + 1, status: "completed", at: at() }, ...row };
    now.messages.push(whole);
    return whole;
  };
  const answerOf = (id) => now.messages.find((each) => each.turn_id === `turn-${id}`);
  const open = () => now.messages.filter((each) => each.role === "user" && !answerOf(each.id));
  /** The answer that runs has its end; the requests that wait for it hear so. */
  const end = (more = {}) => {
    const id = now.running;
    now.running = null;
    const row = add({ id: `a-${id}`, role: "assistant", text: `Answer to ${id}`, turn_id: `turn-${id}`, ...more });
    now.wake.open();
    now.wake = gate();
    return row;
  };
  /** Something the Heinzel says of its own while an answer runs, as the report of a job. */
  const tells = (text) => add({ id: `job-${now.messages.length}`, role: "assistant", text, job_run: "run-1" });
  const session = () => ({
    ...{ session_id: pip, name: "Pip", role: "Helps with house and garden.", state: "awake", profile_revision: 1 },
    appearance: { age: "grown", build: "regular", accessories: ["scarf"], hat: "teal" },
    ...{ messages: structuredClone(now.messages), last_seq: now.messages.length, queue_head: open()[0] ?? null },
    ...{ pending_actions: [], questions: [], contracts: [], attachments: [], schedule: null, has_more: false },
    costs: { spent_usd: 0, session_max_usd: 2, message_max_usd: 0.2, unknown_turns: 0 },
  });
  const answers = {
    "/api/heinzel/session": session,
    "/api/heinzel/sessions": () => ({ sessions: [{ ...session(), updated_at: at(), activity: "idle" }] }),
    "/api/system/runner/chat/heinzel-actions": () => [],
    "/api/heinzel/jobs": () => ({ session_id: pip, jobs: [], asks: [], runs: [], access: [], problem: null }),
    "/api/heinzel/notification-proposals": () => ({ items: [], has_more: false }),
    "/api/heinzel/latest-scheduled-agent-proposal": () => null,
    "/api/heinzel/latest-profile-proposal": () => null,
    "/api/heinzel/connected-read-set-proposal": () => null,
    "/api/heinzel/data-rights": () => ({
      ...{ session_id: pip, ai: "Claude", allowed: [], questions: [], missed: [], kept_in: null },
    }),
    "/api/heinzel/adding": () => ({
      ...{ pictures: true, pictures_why: "", folders: false, folders_why: "", most_bytes: 20_000_000, most_files: 10 },
      ...{ accept: ["text/plain"], endings: [".txt"], goes_to: "Claude", machine: "This Mac" },
    }),
    "/api/heinzel/file-add": ({ name }) => {
      const thing = {
        ...{ id: `thing-${now.things.size + 1}`, name, kind: "text", bytes: 12, says: "", preview: "", here: true },
        ...{ pages: null, width: null, height: null, files: null, sent: false, goes_at: null },
      };
      now.things.set(thing.id, thing);
      return thing;
    },
    "/api/heinzel/files": () => ({ files: [...now.things.values()].filter((thing) => !thing.sent) }),
    "/api/heinzel/chat": (body) => {
      now.got.push(body);
      if (now.refuses && body.when_busy === "steer") return { status: 503, error: "hz is about to restart" };
      const things = (body.things ?? []).map((id) => Object.assign(now.things.get(id), { sent: true }));
      const known = now.messages.find((each) => each.id === body.request_id);
      const { seq } =
        known ??
        add({
          id: body.request_id,
          role: "user",
          text: body.message,
          origin: "web-session",
          ...(things.length ? { things } : {}),
        });
      return { session_id: pip, request_id: body.request_id, disposition: "accepted", inbox_position: seq };
    },
    "/api/heinzel/chat-turn-state": async (_body, query) => {
      await now.state?.passed;
      const request_id = query.get("request_id");
      const running = now.running === request_id;
      const status = running ? "unresolved" : answerOf(request_id) ? "completed" : "pending";
      return { ...{ session_id: pip, request_id, turn_id: `turn-${request_id}` }, status, running, tools: 0 };
    },
    "/api/heinzel/stop-chat-turn": async ({ request_id }) => {
      await now.stop?.passed;
      const answer = end({ ending: "stopped", status: "interrupted", text: "Half of it." });
      return { session_id: pip, request_id, stopping: true, answer, finishing: [] };
    },
    "/api/stream/heinzel/answer-chat": async ({ request_id }) => {
      now.asked.push(request_id);
      // As hz does it: one answer after the other, in the order of the record.
      while (now.running || (!answerOf(request_id) && open()[0]?.id !== request_id)) {
        if (answerOf(request_id)) break;
        await now.wake.passed;
      }
      if (!answerOf(request_id)) {
        now.running = request_id;
        while (now.running === request_id) await now.wake.passed;
      }
      const data = { session_id: pip, request_id, message: answerOf(request_id) };
      return { events: `event: result\ndata: ${JSON.stringify({ data })}\n\n` };
    },
  };
  /** What hz holds of the person's words, in the order of its record. */
  const words = () => now.messages.filter((each) => each.role === "user").map((each) => each.text);
  return { now, answers, late, end, tells, words };
}

/** Runs in the page. Playwright reads no request made of pieces in WebKit: hz gets the same as one text. */
function inOnePiece() {
  const { send } = XMLHttpRequest.prototype;
  XMLHttpRequest.prototype.send = function (body) {
    if (body instanceof Blob) void body.text().then((text) => send.call(this, text));
    else send.call(this, body);
  };
}

async function opened(context, hz) {
  const page = await context.newPage();
  page.on("pageerror", (error) => hz.errors.push(String(error)));
  await page.route(
    (url) => url.pathname.startsWith("/api/"),
    async (route) => {
      const url = new URL(route.request().url());
      const body = await hz.answers[url.pathname]?.(route.request().postDataJSON(), url.searchParams);
      if (hz.late) await new Promise((done) => setTimeout(done, hz.late));
      const reply = body?.events
        ? { contentType: "text/event-stream", body: body.events }
        : body === undefined
          ? { status: 404, json: { error: `no answer for ${url.pathname}` } }
          : { status: Number.isInteger(body?.status) ? body.status : 200, json: body };
      await route.fulfill(reply).catch(() => {}); // the page was loaded anew or closed meanwhile
    },
  );
  await page.goto(`${base}/e2e/chat-add.html?mode=${hz.mode}&heinzel=${pip}`);
  return page;
}

const field = (page) => page.getByRole("textbox", { name: "Message Pip" });
const bubble = (page, text) => page.locator('[data-message-speaker="you"]').filter({ hasText: text });
const button = (page, name) => page.getByRole("button", { name, exact: true });
const press = async (page, target) =>
  (await page.evaluate(() => navigator.maxTouchPoints > 0)) ? target.tap() : target.click();
/** The field takes words, and what stands in it goes with Enter. */
async function says(page, text) {
  await page.waitForFunction(
    () => document.querySelector(".chat-panel-composer textarea")?.disabled === false,
    null,
    waits,
  );
  await field(page).fill(text);
  await field(page).press("Enter");
}
/** From the press on: the words are out of the field, once in the talk, and a line says how they stand. */
async function left(page, text, where) {
  // Two frames, and no call to hz among them: at the walk's gates nothing else could bring the words there.
  await page.evaluate(() => new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done))));
  assert.equal(await field(page).inputValue(), "", `“${text}” has left the field: ${where}`);
  assert.equal(await bubble(page, text).count(), 1, `“${text}” stands in the talk: ${where}`);
}
/** What was typed on stands in the field as it was typed, and the button would send it. */
async function keeps(page, text, where) {
  assert.equal(await field(page).inputValue(), text, `only what was typed on: ${where}`);
  await until(() => button(page, "Send").isEnabled(), { ...waits, message: `Send takes the next one: ${where}` });
}
const lineOf = (page, text) => bubble(page, text).locator("[data-message-state]").first();
const hears = (hz, count, what) => until(() => hz.words().length === count, { ...waits, message: `hz has ${what}` });
const runs = (hz, text) =>
  until(() => hz.now.messages.find((each) => each.id === hz.now.running)?.text === text, {
    ...{ ...waits, message: `the answer to “${text}” runs` },
  });
/** Every message arrived, in this order, none of them twice. */
function arrived(hz, texts, where) {
  assert.deepEqual(hz.words(), texts, `each once and in order: ${where}`);
  const ids = new Map(hz.now.got.map((each) => [each.message, new Set()]));
  for (const each of hz.now.got) ids.get(each.message).add(each.request_id);
  for (const [text, own] of ids)
    assert.equal(own.size, 1, `“${text}” is one message however often it is asked: ${where}`);
}
/** Lets each answer end that is asked for, until none is open. */
async function answered(hz, page) {
  const last = hz.words().at(-1);
  while (
    !hz.now.messages.some(
      (each) =>
        each.role === "assistant" && each.text.endsWith(hz.now.messages.findLast((one) => one.text === last).id),
    )
  ) {
    await until(() => hz.now.running, { ...waits, message: "the next answer runs" });
    hz.end();
  }
  await page.locator("[data-working-line]").waitFor({ state: "detached", ...waits });
}

const TYPED = "and while I am at it";
const walks = {
  /** The answer to another window's message runs, and how it stands is not read yet when the person sends. */
  async twoWindows({ hz, context, where, picture }) {
    const first = await opened(context, hz);
    await says(first, "Plan my week");
    await runs(hz, "Plan my week");
    hz.now.state = gate();
    const second = await opened(context, hz);
    await says(second, "Leave Friday free");
    await left(second, "Leave Friday free", where);
    await field(second).pressSequentially(TYPED);
    await keeps(second, TYPED, where);
    assert.equal(await lineOf(second, "Leave Friday free").getAttribute("data-message-state"), "queued", where);
    assert.deepEqual(hz.words(), ["Plan my week"], "it was still waiting");
    await picture(second, "waits");
    // One more behind it: the first keeps its place.
    await field(second).press("Enter");
    await left(second, TYPED, where);
    await field(second).pressSequentially("half a wo");
    hz.now.state.open();
    await hears(hz, 3, "both messages");
    arrived(hz, ["Plan my week", "Leave Friday free", TYPED], where);
    await answered(hz, second);
    arrived(hz, ["Plan my week", "Leave Friday free", TYPED], where);
    assert.equal(await field(second).inputValue(), "half a wo", `what is being written stays: ${where}`);
    await picture(second, "answered");
  },

  /** One window: two more messages right behind the first, before hz has any of them. */
  async oneWindow({ hz, context, where, picture }) {
    const page = await opened(context, hz);
    await says(page, "Plan my week");
    await left(page, "Plan my week", where);
    for (const text of ["Leave Friday free", "Monday is full"]) {
      await field(page).pressSequentially(text);
      await field(page).press("Enter");
      await left(page, text, where);
    }
    await field(page).pressSequentially(TYPED);
    await hears(hz, 3, "all three");
    await picture(page, "three");
    await answered(hz, page);
    arrived(hz, ["Plan my week", "Leave Friday free", "Monday is full"], where);
    assert.equal(await field(page).inputValue(), TYPED, where);
  },

  /** While an answer is being stopped. */
  async stopped({ hz, context, where, picture }) {
    const page = await opened(context, hz);
    await says(page, "Plan my week");
    await runs(hz, "Plan my week");
    hz.now.stop = gate();
    await press(page, button(page, "Stop"));
    await says(page, "Only Monday");
    await left(page, "Only Monday", where);
    await field(page).pressSequentially(TYPED);
    await keeps(page, TYPED, where);
    assert.equal(await lineOf(page, "Only Monday").getAttribute("data-message-state"), "queued", where);
    await picture(page, "behind-a-stop");
    hz.now.stop.open();
    await hears(hz, 2, "the next message");
    await answered(hz, page);
    arrived(hz, ["Plan my week", "Only Monday"], where);
    assert.equal(await field(page).inputValue(), TYPED, where);
  },

  /** With a file, and the page is loaded anew while it waits. */
  async fileAndReload({ hz, context, where, picture }) {
    const first = await opened(context, hz);
    await says(first, "Plan my week");
    await runs(hz, "Plan my week");
    hz.now.state = gate();
    const second = await opened(context, hz);
    await field(second).waitFor(waits);
    const file = { name: "Plants.txt", mimeType: "text/plain", buffer: Buffer.from("Fern, hosta") };
    await second.locator('input[type="file"]').setInputFiles(file);
    const row = second.getByRole("list", { name: "Goes with your message" });
    await row.getByText("Plants.txt").first().waitFor(waits);
    await until(() => button(second, "Send").isEnabled(), { ...waits, message: "the file is there" });
    await says(second, "Read this list");
    await left(second, "Read this list", where);
    assert.equal(await row.count(), 0, `the file has left the field too: ${where}`);
    await bubble(second, "Read this list").getByText("Plants.txt").first().waitFor(waits);
    await field(second).pressSequentially(TYPED);
    await picture(second, "with-a-file");
    await second.reload();
    await bubble(second, "Read this list").getByText("Plants.txt").first().waitFor(waits);
    assert.equal(await field(second).inputValue(), TYPED, `the draft after a reload: ${where}`);
    assert.equal(await row.count(), 0, `the file stands in one place: ${where}`);
    hz.now.state.open();
    // Nobody knows what the person has seen since: loaded anew it goes when they say so.
    await until(() => button(second, "Send now").isEnabled(), { ...waits, message: `it can be sent: ${where}` });
    assert.equal(await lineOf(second, "Read this list").getAttribute("data-message-state"), "unseen", where);
    assert.deepEqual(hz.words(), ["Plan my week"], `it does not go by itself: ${where}`);
    await picture(second, "reloaded");
    await press(second, button(second, "Send now"));
    await hears(hz, 2, "the message with its file");
    await answered(hz, second);
    arrived(hz, ["Plan my week", "Read this list"], where);
    assert.deepEqual(hz.now.got.at(-1).things, ["thing-1"], where);
    assert.equal(await field(second).inputValue(), TYPED, where);
  },

  /** An answer comes that the person had not seen when they sent: theirs stays, and they take it back. */
  async somethingNew({ hz, context, where, picture }) {
    const first = await opened(context, hz);
    await says(first, "Plan my week");
    await runs(hz, "Plan my week");
    hz.now.state = gate();
    const second = await opened(context, hz);
    await says(second, "Yes");
    await left(second, "Yes", where);
    await button(second, "Take back").waitFor(waits);
    hz.tells("I moved the dentist. Shall I tell them?");
    await bubble(second, "Yes").locator('[data-message-state="unseen"]').waitFor(waits);
    hz.now.state.open();
    await until(() => button(second, "Send now").isEnabled(), { ...waits, message: `the two buttons: ${where}` });
    await picture(second, "something-new");
    assert.deepEqual(hz.words(), ["Plan my week"], `it answers nothing it was not written to: ${where}`);
    await press(second, button(second, "Take back"));
    await until(async () => (await field(second).inputValue()) === "Yes", {
      ...waits,
      message: `in the field: ${where}`,
    });
    assert.equal(await bubble(second, "Yes").count(), 0, where);
    await answered(hz, first);
    arrived(hz, ["Plan my week"], where);
  },

  /** hz refuses it while the person types on: it says so in its place, and goes with one press. */
  async refused({ hz, context, where, picture }) {
    const page = await opened(context, hz);
    await says(page, "Plan my week");
    await runs(hz, "Plan my week");
    hz.now.refuses = true;
    await says(page, "Leave Friday free");
    await field(page).pressSequentially(TYPED);
    await bubble(page, "Leave Friday free").getByText("Not sent").waitFor(waits);
    await keeps(page, TYPED, where);
    await picture(page, "refused");
    hz.now.refuses = false;
    await press(page, bubble(page, "Leave Friday free").getByRole("button", { name: "Try again" }));
    await hears(hz, 2, "it at last");
    await answered(hz, page);
    arrived(hz, ["Plan my week", "Leave Friday free"], where);
    assert.equal(await field(page).inputValue(), TYPED, where);
  },
};

const server = await journeyServer("chat-add", { configFile: "vite.config.ts" });
await server.listen();
const base = `http://127.0.0.1:${server.httpServer.address().port}`;
const done = [];
const failed = [];
try {
  for (const one of which) {
    const [engine, width] = one.split("-");
    const phone = Number(width) < 700;
    const browser = await { chromium, webkit }[engine].launch({ headless: true });
    try {
      for (const late of DELAYS) {
        /** One walk with an hz and windows of its own: they mostly wait for hz, so they go at the same time. */
        const go = async ([name, walk]) => {
          const where = `${name}, ${late} ms late, ${one}`;
          const context = await browser.newContext({
            viewport: { width: Number(width), height: 844 },
            ...(phone ? { hasTouch: true, isMobile: true } : {}),
          });
          await context.addInitScript(inOnePiece);
          const hz = Object.assign(stand(late), { errors: [], mode: phone ? "dark" : "light" });
          const picture = async (page, what) => {
            if (pictures && late === 300) await page.screenshot({ path: `${pictures}/${name}-${what}-${one}.png` });
          };
          try {
            await walk({ hz, context, where, picture });
            assert.deepEqual(hz.errors, []);
            return where;
          } catch (error) {
            failed.push(`${where}: ${error.stack ?? error}`);
            for (const page of context.pages()) await picture(page, "failed").catch(() => {});
            return `failed: ${where}`;
          } finally {
            await context.close();
          }
        };
        const all = Object.entries(walks).filter(([name]) => !onlyWalk || onlyWalk === name);
        done.push(...(await Promise.all(all.map(go))));
      }
    } finally {
      await browser.close();
    }
  }
} finally {
  await server.close();
}
console.log(JSON.stringify(done));
assert.deepEqual(failed, []);
