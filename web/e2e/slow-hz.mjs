// A chat while hz is slow, against a real isolated `hz ui` with a scripted model (tests/e2e/web_slow_hz_test.py). A proxy
// in front of hz answers every read and every message late and keeps the answer's stream open after its result. The page
// is filmed frame by frame: the person's words and a sign of life stand there with the press, the conversation is never
// empty, one can write on while the answer comes, and with the answer the field, the button and the head are ready.
// argv: the app's URL, the browser, then SIZE=CHAT for each size. HZ_SCREENSHOTS: a folder for pictures; HZ_FILM=1:
// print what was filmed and fail for nothing (to compare two builds).
import assert from "node:assert/strict";
import { mkdirSync } from "node:fs";
import http from "node:http";
import { chromium, webkit } from "playwright-core";
import { heinzelComposer, openAppWithSetupClosed, revealChat, toPage } from "./chat-ready.mjs";
import { scaled } from "./timing.mjs";

const [address, engine, ...pairs] = process.argv.slice(2);
const url = new URL(address);
const token = /(?:^#|&)token=([^&]+)/.exec(url.hash)?.[1] ?? "";
const shots = process.env.HZ_SCREENSHOTS;
if (shots) mkdirSync(shots, { recursive: true });
const filming = process.env.HZ_FILM === "1";
const films = [];
const LATE = 700;
/** How late hz is now, in milliseconds; 0 while the app opens. `refuse`: hz takes no message. */
const hz = { late: 0, refuse: false };
/** What hz was asked and has not begun to answer: a failure says whether hz stood still or the page did. */
const unanswered = new Set();

const proxy = http.createServer((request, response) => {
  const target = url.host;
  const headers = { ...request.headers, host: target };
  for (const name of ["origin", "referer"])
    if (headers[name]) headers[name] = headers[name].replace(request.headers.host, target);
  const { pathname } = new URL(request.url, url);
  const chat = /^\/api\/heinzel\//.test(pathname);
  if (hz.refuse && pathname === "/api/heinzel/chat") {
    request.resume();
    response.writeHead(503, { "content-type": "application/json" });
    response.end(JSON.stringify({ error: "hz takes no message now." }));
    return;
  }
  const late = chat ? hz.late : 0;
  const question = { path: pathname };
  unanswered.add(question);
  response.on("close", () => unanswered.delete(question));
  setTimeout(() => {
    const onward = http.request(
      { host: url.hostname, port: url.port, method: request.method, path: request.url, headers },
      (answer) => {
        unanswered.delete(question);
        response.writeHead(answer.statusCode, answer.headers);
        answer.on("data", (part) => response.write(part));
        // The answer is told, and yet the connection stays open.
        answer.on("end", () => setTimeout(() => response.end(), pathname.includes("answer-chat") ? hz.late * 4 : 0));
        answer.on("error", () => response.destroy());
      },
    );
    onward.on("error", () => response.destroy());
    response.on("close", () => onward.destroy());
    request.pipe(onward);
  }, late);
});
await new Promise((ready) => proxy.listen(0, "127.0.0.1", ready));
const { port } = proxy.address();

/** Runs in the page: a picture of the conversation in words, taken before each frame is painted. */
function film() {
  const seen = { frames: [], press: null, result: null };
  window.film = seen;
  let last = "";
  const look = (now) => {
    const panel =
      document.querySelector(".chat-panel-header")?.closest("aside, [role=complementary], [role=tabpanel]") ?? document;
    const field = panel.querySelector(".chat-panel-composer textarea");
    const rows = [...panel.querySelectorAll("[data-message-speaker]")];
    const text = (row) => row.textContent.replace(/\s+/g, " ").trim();
    const own = rows.filter((row) => row.dataset.messageSpeaker === "you").map(text);
    const answers = rows.filter((row) => row.dataset.messageSpeaker === "heinzel");
    const button = [...panel.querySelectorAll("[data-chat-field] button")].at(-1)?.getAttribute("aria-label");
    const shot = {
      own: own.at(-1) ?? "",
      day: panel.querySelectorAll("[data-day-heading]").length > 0,
      alive: panel.querySelector("[data-working-line]") !== null,
      answer: answers.length ? text(answers.at(-1)) : "",
      whole: answers.length > 0 && !("streaming" in answers.at(-1).dataset),
      field: field ? !field.disabled : false,
      typed: field?.value ?? "",
      button: button ?? "",
      head: panel.querySelector(".chat-panel-header")?.textContent.replace(/\s+/g, " ").trim() ?? "",
    };
    const key = JSON.stringify(shot);
    seen.count = (seen.count ?? 0) + 1;
    if (key !== last) seen.frames.push({ at: now, n: seen.count, ...shot });
    last = key;
    requestAnimationFrame(look);
  };
  requestAnimationFrame(look);
  const press = (event) => {
    if (seen.armed && (event.type !== "keydown" || event.key === "Enter")) {
      seen.armed = false;
      seen.press = { at: event.timeStamp, n: seen.count };
    }
  };
  for (const type of ["click", "keydown"]) document.addEventListener(type, press, true);
  const read = ReadableStreamDefaultReader.prototype.read;
  const words = new TextDecoder();
  ReadableStreamDefaultReader.prototype.read = async function (...args) {
    const got = await read.apply(this, args);
    if (
      seen.press &&
      !seen.result &&
      got.value instanceof Uint8Array &&
      words.decode(got.value).includes("event: result")
    )
      seen.result = { at: performance.now(), n: seen.count };
    return got;
  };
  window.arm = () => Object.assign(seen, { frames: [], press: null, result: null, armed: true });
}

const browser = await (engine === "webkit" ? webkit : chromium).launch({ headless: true });
const errors = [];
const check = (good, what) => {
  if (!filming) assert.ok(good, what);
  else if (!good) films.push({ failed: what });
};

async function journey(size, session) {
  const [width, height] = size.split("x").map(Number);
  hz.late = 0;
  const context = await browser.newContext({
    viewport: { width, height },
    serviceWorkers: "block",
    hasTouch: width < 1000,
    colorScheme: width < 1000 ? "dark" : "light",
  });
  await context.addInitScript(film);
  const page = await context.newPage();
  page.on("pageerror", (error) => errors.push(error.message));
  const picture = (name) =>
    shots ? page.screenshot({ path: `${shots}/${name}-${engine}-${width}.png` }) : Promise.resolve();
  const chat = page.getByRole("complementary", { name: "Chat" });
  const field = heinzelComposer(page);
  const send = chat.getByRole("button", { name: "Send", exact: true });
  const open = async (path) => {
    const at = new URL(url);
    at.port = String(port);
    at.pathname = path;
    at.searchParams.set("chat", session);
    await openAppWithSetupClosed(page, at);
  };
  const ready = () =>
    page
      .waitForFunction(
        () => window.film.result && document.querySelector(".chat-panel-composer textarea")?.disabled === false,
        null,
        { timeout: scaled(40000) },
      )
      .catch(async (error) => {
        // What was filmed says whether the words were never sent, never answered, or answered without being seen.
        const { press, result, frames } = await page.evaluate(() => window.film);
        const about = JSON.stringify({
          ...{ press, result, frames: frames.slice(-3), path: new URL(page.url()).pathname },
          unanswered: [...unanswered].map(({ path }) => path),
        });
        throw new Error(`${error.message}\nfilmed: ${about}`);
      });

  /** What the film shows of one turn; `question` is what was sent, `where` names the turn. */
  const judge = async (question, where, frames = 1) => {
    await page.evaluate(() => new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done))));
    const { frames: shown, press, result } = await page.evaluate(() => window.film);
    const from = shown.filter((frame) => frame.at >= press.at || frame.n > press.n);
    const words = from.find((frame) => frame.own.includes(question));
    const alive = from.find((frame) => frame.alive);
    const whole = from.find(
      (frame) => frame.whole && frame.answer.includes(question) && frame.answer.includes("word by word"),
    );
    const free = from.find(
      (frame) =>
        frame.n > (result?.n ?? 0) && frame.field && /^Send$/.test(frame.button) && !/Working/.test(frame.head),
    );
    const told = {
      where: `${where} ${engine} ${size}`,
      words: words && words.n - press.n,
      alive: alive && alive.n - press.n,
      wordsMs: words && Math.round(words.at - press.at),
      ready: free && result && free.n - result.n,
      readyMs: free && result && Math.round(free.at - result.at),
      wholeMs: whole && result && Math.round(whole.at - result.at),
      empty: 0,
    };
    // From the first frame with the words on they never leave, and below them is always something: the line or an answer.
    const gone = words ? from.filter((frame) => frame.n >= words.n && !frame.own.includes(question)) : from;
    const bare = words
      ? from.filter((frame) => frame.n >= words.n && !frame.alive && !frame.answer.includes(question))
      : from;
    for (const [at, frame] of from.entries())
      if (gone.includes(frame) || bare.includes(frame)) told.empty += (from[at + 1]?.at ?? frame.at) - frame.at;
    told.empty = Math.round(told.empty);
    films.push(told);
    check(
      words && words.n - press.n <= frames,
      `own words in frame ${frames} after the press: ${JSON.stringify(told)}`,
    );
    check(alive && alive.n - press.n <= frames, `a sign of life in frame ${frames}: ${JSON.stringify(told)}`);
    check(gone.length === 0, `the words never leave: ${JSON.stringify([told, gone.slice(0, 2)])}`);
    check(bare.length === 0, `never nothing below them: ${JSON.stringify([told, bare.slice(0, 2)])}`);
    // Ready with the answer: the page asks hz for nothing more first, for that would take LATE, nor waits for the end of
    // the stream, which comes after LATE * 4. How many pictures a busy machine paints until then says nothing (hosted
    // Linux, 26 Dec: 1 to 4 pictures, 0 to 212 ms). That nothing stands half ready is what the next check holds.
    check(
      free && free.at - result.at < LATE,
      `field, button and head are ready with the answer: ${JSON.stringify(told)}`,
    );
    check(whole && free && whole.n === free.n, `the answer is whole in that very frame: ${JSON.stringify(told)}`);
    return from;
  };

  // The first message of an empty chat.
  await open("/doctor");
  if (width < 1000) await revealChat(page);
  await field.waitFor();
  await picture("empty");
  hz.late = LATE;
  await field.fill("Are you there?");
  await page.evaluate(() => window.arm());
  await send.click();
  await picture("sent");
  const next = "And what comes next?";
  // Written while the answer comes: hz has not even taken the first one yet.
  const canType = await field.isEnabled();
  check(canType, "one can write while the answer comes");
  if (canType) await field.pressSequentially(next, { delay: 5 });
  await page
    .locator("[data-streaming]")
    .first()
    .waitFor({ timeout: scaled(20000) })
    .catch(() => {});
  await picture("answering");
  await ready();
  await picture("ready");
  const first = await judge("Are you there?", "first");
  check(first.find((frame) => frame.own.includes("Are you there?"))?.day, "Today stands above the first words");
  check((await field.inputValue()) === next, `what was written meanwhile is still there: ${await field.inputValue()}`);
  if (!canType) await field.fill(next);
  // The second one goes with Enter, at once.
  await page.evaluate(() => window.arm());
  await field.press("Enter");
  await ready();
  await judge(next, "second");

  // hz refuses: the bubble says so, and the words are kept.
  hz.refuse = true;
  await field.fill("Do you hear me?");
  await send.click();
  await chat.getByRole("alert").first().waitFor();
  const kept = chat.locator('[data-message-speaker="you"]').last();
  check((await kept.textContent()).includes("Do you hear me?"), "a refused message keeps its words");
  await picture("refused");
  hz.refuse = false;
  await chat.getByRole("button", { name: "Try again" }).first().click();
  await chat
    .locator('[data-message-speaker="heinzel"]:not([data-streaming])')
    .filter({ hasText: "Do you hear me? Here is my answer" })
    .waitFor({ timeout: scaled(20000) });

  // From the box on the page of the Heinzels: the chat opens with the words in it, before it was read.
  hz.late = 0;
  await page.goto("about:blank");
  await open("/heinzel");
  if (width < 1000) await toPage(page); // its link names a chat, and that has the screen of a phone
  const box = page
    .locator("main")
    .getByRole("textbox", { name: /what you want done/ })
    .first();
  // On a narrow window the chat has the whole screen, and one press leads back to the page.
  const back = page.getByRole("button", { name: "Back to the page" });
  await box
    .or(back)
    .first()
    .waitFor({ timeout: scaled(20000) });
  if (await back.isVisible()) await back.click();
  const there = await box.waitFor({ timeout: scaled(20000) }).then(
    () => true,
    () => false,
  );
  if (there) {
    hz.late = LATE;
    await box.fill("Sent from the box?");
    await page.evaluate(() => window.arm());
    await box.press("Enter");
    await ready();
    await picture("from-the-box");
    await judge("Sent from the box?", "box", 3);
  } else check(false, "the box on the page of the Heinzels");
  await context.close();
}

try {
  for (const pair of pairs) await journey(...pair.split("="));
  assert.deepEqual(errors, []);
  console.log(JSON.stringify({ slowHz: filming ? "filmed" : "verified", engine, films }));
} catch (error) {
  console.error(JSON.stringify(films));
  console.error(String(error.stack ?? error).replaceAll(token, "<redacted-session>"));
  process.exitCode = 1;
} finally {
  await browser.close();
  proxy.closeAllConnections();
  proxy.close();
  process.exit(); // what the held streams still keep open is nobody's any more
}
