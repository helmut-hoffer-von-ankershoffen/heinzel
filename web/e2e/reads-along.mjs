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
        if (bubble && ends.length > seen.whole) seen.twice = true;
        seen.frames.push({
          growing: Boolean(bubble),
          letters: bubble?.textContent.length ?? 0,
          top: Math.round(list.scrollTop),
          below: Math.round(end.getBoundingClientRect().bottom - list.getBoundingClientRect().bottom),
          last: Math.round(ends.at(-1)?.getBoundingClientRect().top ?? 0),
        });
      }
      requestAnimationFrame(look);
    };
    look();
  });

/** Forgets what was noted, before the next answer; `whole`: how many answers with that last line stand there already. */
const anew = (page, whole) =>
  page.evaluate((whole) => {
    Object.assign(window.seen, { boxes: [], page: [], frames: [], said: [], live: false, twice: false, whole });
  }, whole);

async function journey(page, width) {
  const picture = (name) =>
    pictures ? page.screenshot({ path: `${pictures}/${name}-${engine}-${width}.png` }) : Promise.resolve();
  const chat = page.getByRole("complementary", { name: "Chat" });
  const composer = heinzelComposer(page);
  const send = chat.getByRole("button", { name: "Send", exact: true });
  const stop = chat.getByRole("button", { name: "Stop", exact: true });
  const growing = chat.locator("[data-streaming]");
  const stands = (text) =>
    chat.locator('[data-message-speaker="heinzel"]:not([data-streaming])').getByText(text).last();
  const patient = { timeout: scaled(60_000) };
  const settled = async () => {
    await growing.waitFor({ state: "detached", ...patient });
    await page.waitForTimeout(400);
    return page.evaluate(() => window.seen);
  };

  // A long answer: whoever is at the end reads along, and nothing but the list moves.
  await openAppWithSetupClosed(page, url);
  await openOrCreateHeinzel(page, "Tell me all about the garden.");
  await watch(page);
  await anew(page, 1);
  await send.click();
  await growing.getByText("Here is what I know").waitFor(patient);
  await picture("first-words");
  await growing.getByText("Bed 4.").waitFor(patient);
  await picture("half");
  await stands("That is all of it.").waitFor(patient);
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

  // Whoever scrolls up stays there, also when the final message takes the place of the growing one.
  await anew(page, 2);
  await composer.fill("The garden again, please.");
  await send.click();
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
  const stayed = await settled();
  await picture("above-whole");
  assert.ok(stayed.frames.some((frame) => frame.growing) && !stayed.frames.at(-1).growing);
  assert.deepEqual([...new Set(stayed.frames.map((frame) => frame.top))], [Math.round(up)], "nothing pulls them down");

  // An answer that is refused leaves the screen while the next one is written.
  await composer.fill("Say it twice.");
  await send.click();
  await growing.getByText("A first try").waitFor(patient);
  await growing.getByText("The second try").waitFor(patient);
  assert.equal(await chat.getByText("A first try").count(), 0, "the refused words are gone");
  await stands("The second try is the one that counts.").waitFor(patient);
  await settled();
  assert.equal(await chat.getByText("A first try").count(), 0);

  // A Stop keeps the words that were read, and says that they were broken off.
  const stops = chat.locator('[data-turn-ending="stopped"]');
  const stopped = await stops.count();
  await composer.fill("Write me a poem.");
  await send.click();
  await growing.getByText("the apples are in").waitFor(patient);
  await stop.click();
  await stops.nth(stopped).waitFor(patient);
  await stands("The gate stands open, the apples are in").waitFor(patient);
  assert.equal(await stops.last().getByText("Stopped by you").count(), 1);
  await picture("stopped");
  await composer.fill("Are you there?");
  await send.click();
  await stands("I am here.").waitFor(patient);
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
    found[width] = await journey(page, width);
    assert.deepEqual(errors, []);
    await context.close();
  }
  process.stdout.write(`${JSON.stringify({ readsAlong: "verified", found })}\n`);
} catch (error) {
  await reportJourneyFailure(page, token, error);
} finally {
  await browser.close();
}
