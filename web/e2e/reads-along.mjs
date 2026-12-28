// An answer that Claude Code writes slowly, against a real isolated `hz ui` with a scripted program
// (tests/e2e/web_reads_along_test.py): its words are read while they come, and the page stays where it is.
// argv: the app's URL and the browser. HZ_READS_ALONG_PICTURES: a folder for pictures of the growing answer.
import assert from "node:assert/strict";
import { chromium, webkit } from "playwright-core";
import { heinzelComposer, openAppWithSetupClosed, openOrCreateHeinzel, reportJourneyFailure } from "./chat-ready.mjs";
import { scaled } from "./timing.mjs";

const [address, engine] = process.argv.slice(2);
const url = new URL(address);
const token = /(?:^#|&)token=([^&]+)/.exec(url.hash)?.[1] ?? "";
url.pathname = "/doctor";
const pictures = process.env.HZ_READS_ALONG_PICTURES;

/** The places on the screen of the line that is read, in the order it had them. */
const places = (seen) => seen.frames.map((frame) => frame.read).filter((at, n, all) => at !== all[n - 1]);

/** Notes every frame: where the message box is, how the page and the list are scrolled, and what a screen reader hears. */
const watch = (page) =>
  page.evaluate(() => {
    window.seen = { boxes: [], page: [], frames: [], said: [], live: false, twice: false };
    const REGIONS = '[aria-live]:not([aria-live="off"]), [role="status"], [role="alert"], [role="log"]';
    new MutationObserver((changes) => {
      for (const { target } of changes) {
        const region = (target instanceof Element ? target : target.parentElement)?.closest(REGIONS);
        const said = region?.textContent?.trim();
        if (said && window.seen.said.at(-1) !== said) window.seen.said.push(said);
      }
    }).observe(document.body, { subtree: true, childList: true, characterData: true });
    const look = () => {
      const { seen } = window;
      const end = document.querySelector("[data-newest]");
      const form = document.querySelector('[aria-label="Chat"] form')?.getBoundingClientRect();
      if (end && form) {
        const list = end.parentElement;
        const bubble = list.querySelector("[data-streaming]");
        const box = `${Math.round(form.top)}+${Math.round(form.height)}`;
        if (bubble && !seen.boxes.includes(box)) seen.boxes.push(box);
        if (bubble && !seen.page.includes(window.scrollY)) seen.page.push(window.scrollY);
        if (bubble?.closest(REGIONS)) seen.live = true;
        const ends = [...list.querySelectorAll('[data-message-speaker="heinzel"] p')].filter(
          (line) => line.textContent === "That is all of it.",
        );
        const read = [...list.querySelectorAll('[data-message-speaker="heinzel"] p')].findLast((line) =>
          line.textContent.startsWith("Bed 4."),
        );
        if (bubble && ends.length > seen.whole) seen.twice = true;
        seen.frames.push({
          growing: Boolean(bubble),
          letters: bubble?.textContent.length ?? 0,
          top: Math.round(list.scrollTop),
          below: Math.round(end.getBoundingClientRect().bottom - list.getBoundingClientRect().bottom),
          last: Math.round(ends.at(-1)?.getBoundingClientRect().top ?? 0),
          read: Math.round(read?.getBoundingClientRect().top ?? 0),
        });
      }
      requestAnimationFrame(look);
    };
    look();
  });

/**
 * Forgets what was noted, before the next answer. Answers with the same last line may stand there already, for both
 * widths talk to one Heinzel: with this one there is one more, never two.
 */
const anew = (page) =>
  page.evaluate(() => {
    const lines = document.querySelectorAll('[aria-label="Chat"] [data-message-speaker="heinzel"] p');
    const whole = [...lines].filter((line) => line.textContent === "That is all of it.").length + 1;
    Object.assign(window.seen, { boxes: [], page: [], frames: [], said: [], live: false, twice: false, whole });
  });

async function journey(page, width, spoken) {
  const picture = (name) =>
    pictures ? page.screenshot({ path: `${pictures}/${name}-${engine}-${width}.png` }) : Promise.resolve();
  const chat = page.getByRole("complementary", { name: "Chat" });
  const composer = heinzelComposer(page);
  const send = chat.getByRole("button", { name: "Send", exact: true });
  const stop = chat.getByRole("button", { name: "Stop", exact: true });
  const growing = chat.locator("[data-streaming]");
  const patient = { timeout: scaled(60_000) };
  const standing = (text) => chat.locator('[data-message-speaker="heinzel"]:not([data-streaming])').getByText(text);
  /** Sends the question and gives the wait for its own answer, not for the same one from before. */
  const ask = async (question, answer) => {
    if (question) await composer.fill(question);
    const before = await standing(answer).count();
    await send.click();
    return () => standing(answer).nth(before).waitFor(patient);
  };
  const settled = async () => {
    await growing.waitFor({ state: "detached", ...patient });
    await page.waitForTimeout(400);
    return page.evaluate(() => window.seen);
  };

  // A long answer: whoever is at the end reads along, and nothing but the list moves.
  await openAppWithSetupClosed(page, url);
  await openOrCreateHeinzel(page, "Tell me all about the garden.");
  await watch(page);
  if (spoken) await standing("I am here.").waitFor(patient); // its last answer at the width before
  await anew(page);
  const told = await ask(null, "That is all of it.");
  await growing.getByText("Here is what I know").waitFor(patient);
  await picture("first-words");
  await growing.getByText("Bed 4.").waitFor(patient);
  await picture("half");
  await told();
  const along = await settled();
  await picture("whole");
  const frames = along.frames.filter((frame) => frame.growing);
  const whole = frames.at(-1).letters;
  assert.ok(
    frames.some((frame) => frame.letters < whole / 3),
    "the first words show long before the last ones",
  );
  assert.deepEqual(
    frames.filter((frame) => frame.below > 1),
    [],
    "the newest words are always in sight",
  );
  assert.equal(along.boxes.length, 1, `the message box stays where it is: ${along.boxes}`);
  assert.deepEqual(along.page, [0], "the page itself does not move");
  assert.equal(along.twice, false, "the answer never stands there twice");
  const before = frames.findLast((frame) => frame.last).last;
  const after = along.frames.at(-1).last;
  assert.ok(Math.abs(after - before) <= 40, `the last line stays in its place: ${before} became ${after}`);
  assert.equal(along.live, false, "the growing answer is in no live region");
  assert.ok(along.said.length <= 6, `a screen reader is not told each piece: ${along.said.join(" | ")}`);
  assert.ok(!along.said.some((said) => said.includes("Bed ")), along.said.join(" | "));

  // Whoever scrolls up stays there, also when the final message takes the place of the growing one. The finished
  // conversation is read late here, as on a busy computer: until then the question stands above its answer all the same.
  await anew(page);
  let read = () => {};
  const late = new Promise((done) => {
    read = done;
  });
  let ended = () => {};
  const written = new Promise((done) => {
    ended = done;
  });
  const conversation = (at) => at.pathname === "/api/heinzel/session";
  // The end of the answer, in the growing message or already in the recorded one that takes its place.
  const last = chat.getByText("That is all of it.");
  const lasts = await last.count();
  await page.route(conversation, async (route) => {
    if ((await last.count()) > lasts) ended();
    await late;
    await route.continue();
  });
  const question = chat.locator('[data-message-speaker="you"]').getByText("The garden again, please.");
  const asked = await question.count();
  const again = await ask("The garden again, please.", "That is all of it.");
  await growing.getByText("Bed 4.").waitFor(patient);
  const up = await chat.locator("[data-newest]").evaluate((end) => {
    end.parentElement.scrollBy(0, -200);
    return end.parentElement.scrollTop;
  });
  await picture("above");
  await page.waitForTimeout(100);
  await page.evaluate(() => {
    window.seen.frames = [];
  });
  await written;
  await page.waitForTimeout(300);
  assert.equal(await question.count(), asked + 1, "the question stays while the conversation is read");
  read();
  await again();
  const stayed = await settled();
  await page.unroute(conversation);
  await picture("above-whole");
  assert.ok(stayed.frames.some((frame) => frame.growing) && !stayed.frames.at(-1).growing);
  assert.equal(stayed.frames[0].top, Math.round(up));
  // Where the line they read stands, not how far the list is scrolled: a list can move under a scroll that stays.
  assert.equal(new Set(stayed.frames.map((frame) => frame.read)).size, 1, `nothing moves it: ${places(stayed)}`);

  // An answer that is refused leaves the screen while the next one is written.
  const second = await ask("Say it twice.", "The second try is the one that counts.");
  await growing.getByText("A first try").waitFor(patient);
  await growing.getByText("The second try").waitFor(patient);
  assert.equal(await chat.getByText("A first try").count(), 0, "the refused words are gone");
  await second();
  await settled();
  assert.equal(await chat.getByText("A first try").count(), 0);

  // A Stop keeps the words that were read, and says that they were broken off.
  const stops = chat.locator('[data-turn-ending="stopped"]');
  const stopped = await stops.count();
  const broken = await ask("Write me a poem.", "The gate stands open, the apples are in");
  await growing.getByText("the apples are in").waitFor(patient);
  await stop.click();
  await stops.nth(stopped).waitFor(patient);
  await broken();
  assert.equal(await stops.last().getByText("Stopped by you").count(), 1);
  await picture("stopped");
  const here = await ask("Are you there?", "I am here.");
  await here();
  await settled();

  // On a phone the chat takes the whole screen: a page that gets its figures late can't push it down.
  if (page.viewportSize().width < 700) {
    const place = () =>
      page.evaluate(() => {
        const top = (selector) => document.querySelector(selector).getBoundingClientRect().top;
        const form = document.querySelector('[aria-label="Chat"] form').getBoundingClientRect();
        return [Math.round(top(".workspace-panel") - top(".workspace-scroll")), Math.round(form.top)];
      });
    const before = await place();
    assert.equal(before[0], 0, "the chat stands right below the top bar");
    await page.evaluate(() => {
      const late = document.createElement("div");
      late.style.height = "120px";
      document.querySelector("main").append(late);
    });
    await page.waitForTimeout(400);
    await picture("page-grew");
    assert.deepEqual(await place(), before, "a page that grows leaves the chat where it is");
  }
  return { said: along.said, moved: after - before, frames: frames.length };
}

const browser = await (engine === "webkit" ? webkit : chromium).launch({ headless: true });
const found = {};
let page;
try {
  for (const width of [1440, 390]) {
    const phone = width < 700;
    const context = await browser.newContext({
      serviceWorkers: "block",
      viewport: { width, height: phone ? 844 : 900 },
      ...(phone ? { hasTouch: true, isMobile: true } : {}),
    });
    page = await context.newPage();
    const errors = [];
    page.on("pageerror", (error) => errors.push(String(error)));
    found[width] = await journey(page, width, phone);
    assert.deepEqual(errors, []);
    await context.close();
  }
  process.stdout.write(`${JSON.stringify({ readsAlong: "verified", found })}\n`);
} catch (error) {
  await reportJourneyFailure(page, token, error);
} finally {
  await browser.close();
}
