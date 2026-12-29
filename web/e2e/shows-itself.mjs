// A Heinzel that changed is seen as it is now, at every place and in every open window, without a reload: its hat by a
// card and its Undo, its shirt on its page, its beard and its tags by a talk, its name on its page, and all of it by
// somebody else (the CLI, a phone). The whole app with a made-up hz, in two windows of one browser and on a phone.
// Usage: node e2e/shows-itself.mjs chromium|webkit; HZ_SHOWS_PICTURES: a folder for pictures.
import assert from "node:assert/strict";
import { mkdirSync } from "node:fs";
import { chromium, webkit } from "playwright-core";
import { helmi, madeUpHz } from "./heinzel-page-hz.mjs";
import { scaled } from "./timing.mjs";
import { journeyServer } from "./vite-server.mjs";

const [engine = "chromium"] = process.argv.slice(2);
const pictures = process.env.HZ_SHOWS_PICTURES;
if (pictures) mkdirSync(pictures, { recursive: true });
const NOTE = "n-0000000001";
const at = () => new Date().toISOString();

const pick = (from, parts) =>
  Object.fromEntries(parts.filter((part) => part in from).map((part) => [part, from[part]]));

/** hz with one Heinzel: every read says how it is now, after as long as a real one takes. */
function changing() {
  const made = madeUpHz("three");
  const { now, answers } = made;
  now.look = { age: "grown", build: "regular", beard: "medium", hat: "teal", shirt: "ochre", accessories: [] };
  let [seq, tags, asks, done, before] = [10, ["choir"], [], [], null];
  /** As in hz: every change has a number, and says which parts it is about. */
  const news = [{ number: 1000, parts: [] }];
  const number = () => news.at(-1).number;
  const tell = (...parts) => news.push({ number: number() + 1, parts });
  /** What the next answer of its chat does. */
  let told = {};
  const rows = [];
  const says = (role, text, more = {}) => {
    seq += 1;
    tell("self", "chat");
    rows.push({ id: `m${seq}`, seq, role, text, status: "completed", at: at(), origin: "web-session", ...more });
    return rows.at(-1);
  };
  const change = ({ tags: others, ...what }) => {
    before = { name: now.name, look: now.look };
    Object.assign(now, what, { revision: now.revision + 1 });
    tags = others ?? tags;
    seq += 1;
    tell("self", "changes", ...(others ? ["notes", "topics", "mind"] : []));
  };
  says("user", "Good morning!");
  says("assistant", "Good morning, Ada.", { turn_id: "t1" });
  const [session, sessions, jobs] = ["session", "sessions", "jobs"].map((name) => answers[`/api/heinzel/${name}`]);
  const changes = (undone) => ({
    ...{ session_id: helmi, elsewhere: [], offered: [], more: false },
    changes: before
      ? [
          {
            ...{ change_id: "change-look", at: at(), by: "person", asked: true, after_reading: false, why: "" },
            ...{ turn_id: null, kind: "changed", job_id: null, title: "", through: "", line: "A blue hat", parts: [] },
            ...{ undoes: [], undone, undo: undone ? null : { also: [], result: [] }, no_undo: "" },
          },
        ]
      : [],
  });
  const here = { heinzel: helmi, workspace: "", workspace_name: "" };
  const line = { other: null, topic: "choir", messages: 3, last: at(), follows: true };
  let undone = false;
  Object.assign(answers, {
    "/api/heinzel/session": () => ({ ...session(null, null), last_seq: seq, messages: [...rows] }),
    "/api/heinzel/sessions": () => ({
      sessions: sessions().sessions.map((one) => ({ ...one, last_seq: seq, updated_at: at() })),
    }),
    "/api/heinzel/jobs": () => ({ ...jobs(null, null), asks, done }),
    "/api/heinzel/changes": () => changes(undone),
    "/api/heinzel/profile": ({ name, appearance, parts }) => {
      change({
        name: !parts || parts.includes("name") ? name : now.name,
        look: parts ? { ...now.look, ...pick(appearance, parts) } : appearance,
      });
      return answers["/api/heinzel/session"]();
    },
    "/api/heinzel/answer-ask": () => {
      change({ look: asks[0].other.itself.look });
      done = [
        {
          ...{ ask_id: asks[0].ask_id, kind: "card", turn_id: "t1", at: at(), yes: true, about: "other" },
          ...{ session_id: helmi, name: now.name, look: now.look, did: "changed", says: "a blue hat", stands: "so" },
          changes: changes(false).changes,
        },
      ];
      asks = [];
      tell("asks", "jobs");
      const changed = { session_id: helmi, name: now.name, changes: ["change-look"], retired: false };
      return { ...answers["/api/heinzel/jobs"](), changed };
    },
    "/api/heinzel/undo-change": () => {
      change(before);
      undone = true;
      done = done.map((one) => ({ ...one, says: "a teal hat", stands: "undone" }));
      return changes(undone);
    },
    "/api/heinzel/chat": ({ request_id, message }) => {
      says("user", message, { id: request_id });
      return { session_id: helmi, request_id, inbox_position: seq };
    },
    "/api/heinzel/answer-chat": ({ request_id }) => {
      change(told);
      return { session_id: helmi, request_id, message: says("assistant", "Done.", { turn_id: `t${seq}` }) };
    },
    "/api/heinzel/latest-scheduled-agent-proposal": () => undefined,
    "/api/heinzel/web-searches": () => ({ session_id: helmi, question: null, turns: [] }),
    "/api/heinzel/todo": () => ({ session_id: helmi, items: [] }),
    "/api/heinzel/tool-activity": () => ({ session_id: helmi, items: [] }),
    "/api/heinzel/messages": () => ({ messages: [], more: false, zone: "Europe/Berlin" }),
    "/api/system/runner/chat/heinzel-actions": () => [],
    "/api/heinzel/crew-net": () => ({
      heinzels: [{ ...here, name: now.name, gone: false, look: now.look }],
      lines: [{ ...line, one: { ...here, name: now.name } }],
      topics: [{ topic: "choir", messages: 3 }],
      left_out: 0,
      missing: [],
    }),
    "/api/heinzel/note": (_, query) =>
      query.get("note") === NOTE
        ? {
            row: {
              ...{ note: NOTE, kind: "Heinzel", title: now.name, workspace: "larch", mine: true, file: "larch/x.md" },
              ...{ begins: "", tags, by: { name: now.name, heinzel: helmi, turn: "" }, at: at(), links: 0 },
              ...{ mark: { private: [], strangers: false }, heinzel: helmi, away: null },
            },
            ...{ version: `v${seq}`, text: "My day.", head: {}, links_to: [], linked_from: [], versions: [] },
            standing: {
              ...{ status: "stable", fresh: "", stale_after: "", instead: null, tier: "unverified" },
              ...{ checks: [], sources: [] },
            },
            ...{ sections: [], can_undo: false, shown: null },
          }
        : { row: { mark: { private: [], strangers: false }, tags }, sections: [], links_to: [] },
  });
  /** What was told after `since`, in one piece, with the Heinzel as it is now. */
  const newsSince = (since) => {
    const parts = [...new Set(news.filter((one) => one.number > since).flatMap((one) => one.parts))];
    const [row] = answers["/api/heinzel/sessions"]().sessions.filter((one) => one.session_id === helmi);
    const beside = { profile_revision: now.revision, intelligence: { level: "auto" }, role: null, tags };
    const one = { number: number(), parts, now: row, ...beside, asks: asks.map((ask) => ask.ask_id) };
    return {
      ...{ number: number(), all: false, heinzels: parts.length ? [one] : [] },
      shared: parts.filter((part) => part === "notes" || part === "topics"),
    };
  };
  answers["/api/heinzel/news"] = (_, query) => newsSince(Number(query.get("since")));
  const serve = (page) =>
    page.route(
      (url) => url.pathname.startsWith("/api/"),
      async (route) => {
        const [request, url] = [route.request(), new URL(route.request().url())];
        // hz ends its stream now and then, here after each word, and the window opens the next one a second later.
        if (url.pathname === "/api/system/notify/stream") {
          const said = newsSince(Number(url.searchParams.get("since") ?? number()));
          const body = `event: heinzels\ndata: ${JSON.stringify(said)}\n\n`;
          return route.fulfill({ contentType: "text/event-stream", body });
        }
        const before = number();
        const path = url.pathname.replace("/api/stream/", "/api/");
        const answer = answers[path]?.(request.method() === "POST" ? request.postDataJSON() : null, url.searchParams);
        await new Promise((done) => setTimeout(done, 40));
        if (answer === undefined) return route.fulfill({ status: 404, json: { error: `no answer for ${path}` } });
        // A read says the number from before it began, a press the one of what it changed.
        const headers = { "X-Heinzel-News": String(request.method() === "GET" ? before : number()) };
        if (path === url.pathname) return route.fulfill({ json: answer, headers });
        const body = `event: result\ndata: ${JSON.stringify({ data: answer })}\n\n`;
        return route.fulfill({ contentType: "text/event-stream", body, headers });
      },
    );
  return {
    ...{ serve, change, now },
    tags: () => tags,
    willDo: (what) => {
      told = what;
    },
    asks: (look, looks) => {
      undone = false;
      asks = [
        {
          ...{ ask_id: "ask-look", session_id: helmi, by: "person", why: "", state: "open", digest: "a".repeat(64) },
          ...{ asked_at: at(), access: null, has: { may: [] }, job: null, day: null, was: null, role: null },
          ...{ was_role: "", heinzel: null, guessed: [], heard: null, touches: [], after_reading: true, problem: null },
          ...{ skill: null, talk: null, wake: null, look: now.look },
          other: {
            ...{ session_id: helmi, name: now.name, job: null, job_id: null, several: false, state: null },
            ...{ until: null, job_is: null },
            itself: { name: null, role: null, look, was_look: now.look, looks },
          },
        },
      ];
    },
  };
}

const server = await journeyServer("crew");
await server.listen();
const root = server.resolvedUrls.local[0].replace(/\/$/, "");
const browser = await { chromium, webkit }[engine].launch({ headless: true });
const errors = [];
const took = {};

/** What a window shows of it: each figure that is no choice on a question, and the name where it stands by itself. */
const shown = (page) =>
  page.evaluate(() =>
    [...document.querySelectorAll("svg[data-view]")]
      // The one at the top of the window is hz itself, and always looks the same.
      .filter((one) => !one.closest("[data-asks-you]") && one.dataset.age !== "young")
      .map(({ dataset: { hat, shirt, beard } }) => `${hat} ${shirt} ${beard}`),
  );

/** Every window says how it is now; `many`: so many figures at least. The answer is how long that took. */
async function everywhere(hz, step, windows, patience = 5_000) {
  const began = Date.now();
  const { hat, shirt, beard } = hz.now.look;
  const wanted = `${hat} ${shirt} ${beard}`;
  for (const { page, many, words = [] } of windows) {
    let last = [];
    while (true) {
      last = await shown(page);
      const text = await page.evaluate(() => document.body.textContent);
      const says = words.every((word) => text.includes(word.replace("{name}", hz.now.name)));
      if (last.length >= many && last.every((one) => one === wanted) && says) break;
      // Without the mend it takes up to half a minute, or for ever.
      if (Date.now() - began > scaled(patience)) {
        if (pictures) await page.screenshot({ path: `${pictures}/failed-${step}-${engine}.png` });
        assert.deepEqual({ last, says }, { last: last.map(() => wanted), says: true }, `${step} on ${page.url()}`);
        assert.fail(`${step}: ${last.length} figures of ${many}, ${words}`);
      }
      await page.waitForTimeout(20);
    }
  }
  return Date.now() - began;
}

const show = (page, place) => page.goto(`${root}/e2e/crew.html?at=${encodeURIComponent(place)}`);
const PAGE = `/heinzel/${helmi}?chat=${helmi}`;
const press = async (page, name, from = page) => from.getByRole("button", { name, exact: true }).first().click();

async function desk() {
  const hz = changing();
  const context = await browser.newContext({ viewport: { width: 1280, height: 900 }, timezoneId: "Europe/Berlin" });
  const open = async () => {
    const page = await context.newPage();
    page.on("pageerror", (error) => errors.push(String(error)));
    page.setDefaultTimeout(scaled(20_000));
    await hz.serve(page);
    return page;
  };
  const [mine, other] = [await open(), await open()];
  const picture = async (step) => {
    if (!pictures) return;
    await mine.screenshot({ path: `${pictures}/${step}-page-${engine}.png` });
    await other.screenshot({ path: `${pictures}/${step}-other-window-${engine}.png` });
  };
  const own = { page: mine, many: 5, words: ["{name}"] };
  /** The other window is at `place` before anything changes; the first time it opens there takes as long as it takes. */
  const beside = async (place, many, words = [], opens = async () => {}) => {
    await show(other, place);
    await opens();
    const window = { page: other, many, words };
    await everywhere(hz, `before-${place.split("?")[0].split("/").at(-1)}`, [window], 20_000);
    return window;
  };
  hz.asks({ ...hz.now.look, hat: "blue" }, "a blue hat");
  await show(mine, PAGE);
  await mine.getByRole("button", { name: "Change Helmi", exact: true }).waitFor();
  await everywhere(hz, "begins", [{ ...own, many: 4 }]);
  await picture("0-card");

  const list = await beside("/heinzel", 2, ["{name}"]);
  await press(mine, "Change Helmi");
  await mine.getByText("Saved: a blue hat.").first().waitFor();
  took.hat = await everywhere(hz, "hat", [{ ...own, words: ["a blue hat"] }, list]);
  assert.equal(hz.now.look.hat, "blue");
  await picture("1-hat");
  await press(mine, "Undo: A blue hat");
  await mine.getByText("Undone: a teal hat again.").first().waitFor();
  took["hat-undone"] = await everywhere(hz, "hat-undone", [own, list]);
  assert.equal(hz.now.look.hat, "teal");

  // The net draws it as a figure of its own, which comes with an answer of its own.
  const picked = () => other.getByRole("radio", { name: "Picture" }).click();
  const crew = await beside(`/heinzel/${helmi}?inside=crew`, 5, [], picked);
  assert.equal(await other.locator("[data-net-dot] svg[data-view]").count(), 1);
  const main = mine.getByRole("main");
  await press(mine, "Change the look");
  await main.getByRole("radio", { name: "Change the shirt" }).click();
  await main.getByRole("radiogroup", { name: "Shirt" }).getByRole("radio", { name: "Purple" }).click();
  took.shirt = await everywhere(hz, "shirt", [own, crew]);
  assert.equal(hz.now.look.shirt, "purple");
  await picture("2-shirt");
  await press(mine, "Done", main);

  const week = await beside("/heinzel/week", 2, ["{name}"]);
  const field = mine.locator(".chat-panel-composer textarea");
  const say = async (words, does) => {
    hz.willDo(does);
    await field.fill(words);
    await field.press("Enter");
    await mine.getByText(words).waitFor();
    await mine.waitForFunction((count) => document.body.textContent.split("Done.").length > count, said);
    said += 1;
  };
  let said = 1;
  await say("Grow a long beard", { look: { ...hz.now.look, beard: "long" } });
  took.beard = await everywhere(hz, "beard", [own, week]);
  await picture("3-beard");

  const chat = await beside(`/?chat=${helmi}`, 3, ["{name}"]);
  await press(mine, "Change the name", main);
  await main.getByLabel("Name", { exact: true }).fill("Fritz");
  await press(mine, "Save", main);
  took.name = await everywhere(hz, "name", [own, chat]);
  assert.equal(hz.now.name, "Fritz");
  for (const page of [mine, other]) await page.getByRole("textbox", { name: "Message Fritz" }).waitFor();
  await picture("4-name");

  const note = await beside(`/heinzel/note/${NOTE}`, 1, ["#choir", "{name}"]);
  await say("Your tag is garden, too", { tags: ["choir", "garden"] });
  took.tags = await everywhere(hz, "tags", [
    { ...own, words: ["#choir", "#garden"] },
    { ...note, words: ["#garden"] },
  ]);
  assert.equal(await main.getByRole("list", { name: "The tags of Fritz" }).getByRole("button").count(), 2);
  await picture("5-tags");

  // The CLI, a phone, another Heinzel: nothing was pressed here and nobody touches the window. hz says so on its stream.
  const page = await beside(`/heinzel/${helmi}`, 3, ["{name}"]);
  hz.change({ name: "Pip", look: { ...hz.now.look, hat: "green", shirt: "slate", beard: "short" } });
  took.elsewhere = await everywhere(hz, "elsewhere", [own, page]);
  await picture("6-elsewhere");
  await context.close();
}

/** On a phone the page and the chat take turns; both are there with the new look when the person goes from one to the other. */
async function phone() {
  const hz = changing();
  const context = await browser.newContext({
    ...{ viewport: { width: 390, height: 844 }, timezoneId: "Europe/Berlin", hasTouch: true },
    ...(engine === "chromium" ? { isMobile: true } : {}),
  });
  const page = await context.newPage();
  page.on("pageerror", (error) => errors.push(String(error)));
  page.setDefaultTimeout(scaled(20_000));
  await hz.serve(page);
  hz.asks({ ...hz.now.look, hat: "blue" }, "a blue hat");
  await show(page, `/?chat=${helmi}`);
  await press(page, "Change Helmi");
  await page.getByText("Saved: a blue hat.").first().waitFor();
  took["on a phone"] = await everywhere(hz, "phone-chat", [{ page, many: 3, words: ["a blue hat"] }]);
  if (pictures) await page.screenshot({ path: `${pictures}/phone-chat-${engine}.png` });
  await press(page, "Open Helmi");
  await page.getByRole("heading", { level: 1, name: "Helmi" }).waitFor();
  await everywhere(hz, "phone-page", [{ page, many: 3, words: ["#choir"] }]);
  if (pictures) await page.screenshot({ path: `${pictures}/phone-page-${engine}.png` });
  await context.close();
}

/** The menu of a widget a Heinzel made, on Today: a press anywhere outside closes it, with a mouse and with a finger. */
async function menu(finger) {
  const hz = madeUpHz("three");
  const artifact = {
    ...{ artifact_id: "art-00000001", kind: "widget", title: "Random number", places: ["today"], size: "small" },
    ...{ shows: { kind: "random", low: 1, high: 100 }, order: 0, made_at: at() },
  };
  hz.answers["/api/heinzel/artifacts"] = () => ({
    artifacts: [
      {
        ...{ artifact, session_id: helmi, name: hz.now.name, look: hz.now.look, version: 1, saved_at: at() },
        ...{ makes_itself: true, after_reading: false },
      },
    ],
  });
  const context = await browser.newContext({
    ...{ viewport: finger ? { width: 390, height: 844 } : { width: 1280, height: 900 }, hasTouch: finger },
    ...(finger && engine === "chromium" ? { isMobile: true } : {}),
  });
  const page = await context.newPage();
  page.on("pageerror", (error) => errors.push(String(error)));
  page.setDefaultTimeout(scaled(20_000));
  await page.route(
    (url) => url.pathname.startsWith("/api/"),
    (route) => {
      const url = new URL(route.request().url());
      const answer = hz.answers[url.pathname]?.(null, url.searchParams);
      return answer === undefined ? route.fulfill({ status: 404, json: {} }) : route.fulfill({ json: answer });
    },
  );
  await show(page, "/");
  const dots = page.getByRole("button", { name: "Change Random number" });
  const list = page.getByRole("menu", { name: "Change Random number" });
  const use = (on, options) => (finger ? on.tap(options) : on.click(options));
  await use(dots);
  await list.waitFor();
  // The page's own margin: no control, and nothing that takes the focus.
  await use(page.locator("main"), { position: { x: 16, y: 400 } });
  await list.waitFor({ state: "detached" });
  assert.equal(await dots.evaluate((button) => button === document.activeElement), false, "no jump back to the dots");
  await use(dots);
  await list.waitFor();
  await use(dots);
  await list.waitFor({ state: "detached" });
  await context.close();
}

try {
  await menu(false);
  await menu(true);
  await desk();
  await phone();
} catch (error) {
  console.error(errors.join("\n"));
  throw error;
} finally {
  await browser.close();
  await server.close();
}
assert.deepEqual(errors, []);
console.log(JSON.stringify(took));
