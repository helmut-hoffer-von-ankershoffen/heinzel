// A chat of more than 25 questions against a real isolated `hz ui` with a scripted model (tests/e2e/web_long_chat_test.py):
// it opens at its end, a new question and its answer stay in view, and older messages come in above without a jump, by
// the button and by scrolling up.
// argv: the app's URL, the browser, a chat of 25 questions and one of 90; each at a desktop's and a phone's width.
// HZ_SCREENSHOTS: a folder for pictures.
import assert from "node:assert/strict";
import { mkdirSync } from "node:fs";
import { chromium, webkit } from "playwright-core";
import { heinzelComposer, openAppWithSetupClosed, revealChat } from "./chat-ready.mjs";
import { scaled } from "./timing.mjs";

const [address, engine, short, long] = process.argv.slice(2);
const url = new URL(address);
const token = /(?:^#|&)token=([^&]+)/.exec(url.hash)?.[1] ?? "";
const shots = process.env.HZ_SCREENSHOTS;
if (shots) mkdirSync(shots, { recursive: true });
const errors = [];
/** The last message of each chat, as far as this walk has come. */
const newest = { [short]: "Answer 24", [long]: "Answer 89" };
const browser = await (engine === "webkit" ? webkit : chromium).launch({ headless: true });

async function journey(width) {
  const context = await browser.newContext({ viewport: { width, height: 844 }, serviceWorkers: "block" });
  const page = await context.newPage();
  page.on("pageerror", (error) => errors.push(error.message));
  const picture = (name) =>
    shots ? page.screenshot({ path: `${shots}/${name}-${engine}-${width}.png` }) : Promise.resolve();
  const chat = page.getByRole("complementary", { name: "Chat" });
  const older = chat.getByRole("button", { name: "Older messages", exact: true });
  const rows = chat.locator("[data-message-speaker]");
  const said = (text) => rows.filter({ has: page.getByText(text, { exact: true }) });

  /** The whole message stands between the header and the composer. */
  const inView = async (text) => {
    const seen = () =>
      said(text)
        .last()
        .evaluate((row) => {
          const list = row.closest("[data-conversation]") ?? row.parentElement;
          const [at, box] = [row.getBoundingClientRect(), list.getBoundingClientRect()];
          return at.top >= box.top - 1 && at.bottom <= box.bottom + 1;
        });
    await said(text)
      .last()
      .waitFor({ timeout: scaled(30000) });
    for (let tries = 0; tries < 50 && !(await seen()); tries++) await page.waitForTimeout(100);
    assert.ok(await seen(), `"${text}" is in view at ${width}`);
  };

  /** The chat's last message is the last one in the list, and in view. */
  const atItsEnd = async (session) => {
    await inView(newest[session]);
    assert.ok(
      await rows.last().evaluate((row, text) => row.textContent.includes(text), newest[session]),
      `"${newest[session]}" is the last message at ${width}`,
    );
  };

  /** Opens the chat as a link does, and waits until one can write in it. */
  const open = async (session) => {
    const at = new URL(url);
    at.pathname = "/doctor";
    at.searchParams.set("chat", session);
    await openAppWithSetupClosed(page, at);
    if (width < 700) await revealChat(page);
    await heinzelComposer(page).waitFor({ timeout: scaled(30000) });
  };

  const ask = async (session, question) => {
    await heinzelComposer(page).fill(question);
    await chat.getByRole("button", { name: "Send", exact: true }).click();
    await inView(`You asked: ${question}`);
    // The answer is whole and read back: only now it could be gone again.
    await page.waitForFunction(
      () =>
        !document.querySelector("[data-streaming]") &&
        !document.querySelector(".chat-panel-composer textarea").disabled,
      null,
      { timeout: scaled(30000) },
    );
    newest[session] = `You asked: ${question}`;
    await inView(question);
    await atItsEnd(session);
    assert.equal(await said(question).count(), 1, "the question stands there once");
  };

  await open(short);
  await atItsEnd(short);
  await ask(short, `The first one after 25, at ${width}?`);
  await ask(short, `And one more, at ${width}?`);
  await picture("a-new-answer-stays");

  await open(long);
  await atItsEnd(long);
  assert.equal(await said("Question 0").count(), 0, "a long chat opens with its newest messages only");
  await picture("opened-at-its-end");
  /** Older messages wait here until the walk has looked where everything stands: `free` lets one page go. */
  const held = [];
  let asked = 0;
  await page.route(
    (to) => to.pathname === "/api/heinzel/session" && to.searchParams.has("cursor"),
    async (route) => {
      asked += 1;
      await new Promise((free) => held.push(free));
      await route.continue();
    },
  );
  const list = page.locator("[data-conversation]");
  /** Two frames, in which a browser may still move what it scrolls. */
  const frames = () =>
    page.evaluate(() => new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done))));
  /** The first message that the eye is on, and how far below the top of the window it stands. */
  const eyeOn = () =>
    list.evaluate((box) => {
      const { top } = box.getBoundingClientRect();
      const row = [...box.querySelectorAll("[data-message-speaker]")].find(
        (one) => one.getBoundingClientRect().bottom > top,
      );
      return { id: row.id, top: row.getBoundingClientRect().top };
    });
  const isHeld = async () => {
    for (let tries = 0; tries < 100 && held.length === 0; tries++) await page.waitForTimeout(scaled(50));
    assert.equal(held.length, 1, `one page of older messages is asked for at ${width}`);
  };
  /** The page that was held comes in, and the message that was read stays where it was. */
  const comesIn = async (how) => {
    await frames();
    const [first, count, eye] = [await rows.first().getAttribute("id"), await rows.count(), await eyeOn()];
    held.shift()();
    await page.waitForFunction((id) => document.querySelector("[data-message-speaker]").id !== id, first);
    await frames();
    // Its day may stand on another message now, whose line is above it.
    const now = await page.locator(`#${eye.id}`).evaluate((row) => row.getBoundingClientRect().top);
    assert.ok(Math.abs(now - eye.top) < 2, `no jump ${how} at ${width}: ${eye.top} became ${now}`);
    assert.ok((await rows.count()) > count, "older messages came in");
    await picture(`older-${await rows.count()}`);
  };

  // By the button alone, pressed where the list stands: the focus of a browser would scroll to it, and that asks, too.
  await older.evaluate((button) => button.focus({ preventScroll: true }));
  assert.equal(asked, 0, "nothing older is asked for at the end of the chat");
  await page.keyboard.press("Enter");
  await isHeld();
  const loading = chat.locator('button[aria-busy="true"][aria-disabled="true"]');
  await loading.waitFor();
  await page.keyboard.press("Enter");
  await frames();
  assert.equal(asked, 1, "a press while a page is on its way asks for nothing more");
  assert.ok(await loading.evaluate((button) => button === document.activeElement), "the button keeps the keyboard");
  await comesIn("after a press");
  assert.ok(await page.evaluate(() => document.activeElement !== document.body), "the keyboard keeps its place");

  // By scrolling up, as somebody reads: the next page comes by itself before the list is at its beginning.
  let scrolls = 0;
  while (await older.count()) {
    assert.ok(++scrolls < 50, `the first message is reached at ${width}`);
    // A step at a time, until so little is left above that hz reads on.
    for (let steps = 0; steps < 200 && held.length === 0; steps++) {
      const above = await list.evaluate((box) => {
        box.scrollTop -= 300;
        return box.scrollTop;
      });
      await frames();
      await page.waitForTimeout(20);
      if (above <= 0) break;
    }
    await isHeld();
    await comesIn("while scrolling up");
  }
  assert.ok(scrolls > 1, "more than one page came in by scrolling");
  await said("Question 0").first().waitFor();
  assert.equal(await said(newest[long]).count(), 1, "the newest message still stands at the end");
  await ask(long, `At the end again, at ${width}?`);
  assert.equal(await said("Question 0").count(), 1, "what was read back stays");
  await context.close();
}

try {
  for (const width of [1280, 390]) await journey(width);
  assert.deepEqual(errors, []);
  console.log(JSON.stringify({ longChat: "verified", engine }));
} catch (error) {
  console.error(String(error.stack ?? error).replaceAll(token, "<redacted-session>"));
  process.exitCode = 1;
} finally {
  await browser.close();
}
