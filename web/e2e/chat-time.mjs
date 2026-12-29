// Going back in time in a chat of 5,000 messages, against a real isolated `hz ui` (tests/e2e/web_chat_time_test.py, ADR
// 0234). argv: the app's URL, the browser, the chat, the words that were said on the Tuesday of last week.
// It measures too, and prints the numbers. HZ_SCREENSHOTS: a folder for pictures.
import assert from "node:assert/strict";
import { mkdirSync, readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { chromium, webkit } from "playwright-core";
import { heinzelComposer, openAppWithSetupClosed, openSearch, revealChat } from "./chat-ready.mjs";
import { scaled } from "./timing.mjs";

const [address, engine, session, tuesday] = process.argv.slice(2);
const url = new URL(address);
const token = /(?:^#|&)token=([^&]+)/.exec(url.hash)?.[1] ?? "";
const shots = process.env.HZ_SCREENSHOTS;
if (shots) mkdirSync(shots, { recursive: true });
const axe = readFileSync(createRequire(import.meta.url).resolve("axe-core/axe.min.js"), "utf8");
const errors = [];
const numbers = {};
const browser = await (engine === "webkit" ? webkit : chromium).launch({ headless: true });

async function journey(width, colorScheme) {
  const touch = width < 700;
  const context = await browser.newContext({
    viewport: { width, height: 844 },
    colorScheme,
    hasTouch: touch,
    isMobile: touch && engine === "chromium",
    serviceWorkers: "block",
  });
  const page = await context.newPage();
  page.on("pageerror", (error) => errors.push(error.message));
  const key = `${width}-${colorScheme}`;
  const picture = async (name) => {
    if (!shots) return;
    if (name !== "4-drag") await page.waitForTimeout(400); // the messages of another place fade in
    await page.screenshot({ path: `${shots}/${name}-${engine}-${key}.png` });
  };
  const chat = page.getByRole("complementary", { name: "Chat" });
  const date = chat.locator("[data-chat-date]");
  const rail = chat.getByRole("slider", { name: "Time in this chat" });
  const newest = chat.getByRole("button", { name: "Newest messages", exact: true });
  const back = chat.getByRole("button", { name: "Back to where you were", exact: true });
  const list = chat.locator("[data-conversation]");
  /** The number of the message at the reading line. */
  const reads = () =>
    list.evaluate((box) => {
      const line = box.getBoundingClientRect().top + 77;
      const rows = [...box.querySelectorAll('[id^="message-"]')];
      return Number((rows.findLast((row) => row.getBoundingClientRect().top <= line) ?? rows[0]).id.slice(8));
    });
  const until = async (what, holds) => {
    for (let tries = 0; tries < 100 && !(await holds()); tries++) await page.waitForTimeout(50);
    assert.ok(await holds(), `${what} (${engine}, ${key})`);
  };

  const at = new URL(url);
  at.pathname = "/doctor";
  at.searchParams.set("chat", session);
  await openAppWithSetupClosed(page, at);
  if (touch) await revealChat(page);
  await heinzelComposer(page).waitFor({ timeout: scaled(30000) });
  await date.waitFor({ timeout: scaled(30000) });
  await until("the end is in view and offers no way to itself", async () => !(await newest.isVisible()));
  await picture("1-end");

  // Any day in two presses: the date, then the day.
  await date.click();
  // Beside the date as a window, on a phone as a sheet from below.
  const dialog = page.getByRole(touch ? "complementary" : "dialog", { name: "Go back in time" });
  await dialog.waitFor();
  await picture("2-month");
  await page.evaluate(axe);
  const faults = await page.evaluate(async () => {
    const { violations } = await window.axe.run(document.querySelector('[aria-label="Go back in time"]'));
    return violations.map(({ id, nodes }) => `${id}: ${nodes[0]?.html}`);
  });
  assert.deepEqual(faults, [], "the panel is for everybody");
  const handle = chat.locator("[data-time-grip]");
  // It comes with the movement and can be taken from then on: asked before that, it is not there yet, and not gone either.
  if (touch)
    await handle.evaluate((node) => {
      const came = () => {
        window.handleCame ||= getComputedStyle(node).pointerEvents === "auto";
      };
      window.handleCame = false;
      document.querySelector("[data-conversation]").addEventListener("scroll", () => requestAnimationFrame(came));
    });
  await dialog.getByRole("button", { name: "Last week", exact: true }).click();
  await dialog.waitFor({ state: "detached" });
  await until("last week is on the screen, with the way to the end", () => newest.isVisible());
  await picture("3-last-week");

  // The handle leaves the talk alone once nothing moves.
  if (touch) {
    await until("the handle came with the movement", () => page.evaluate(() => window.handleCame));
    await until("the handle is gone", () =>
      handle.evaluate((node) => {
        const { opacity, pointerEvents } = getComputedStyle(node);
        return pointerEvents === "none" && opacity === "0";
      }),
    );
  }
  await picture("3-rests");

  // The way back is one press, and leads to the end it came from.
  await back.click();
  await until("it is the end again", async () => !(await newest.isVisible()) && !(await back.isVisible()));

  // A day of a month before: from the press to the talk.
  await date.click();
  await dialog.getByRole("button", { name: "Month before", exact: true }).click();
  const day = dialog.locator("td button:not([aria-disabled=true])").first();
  await day.waitFor();
  const was = await reads();
  numbers[`day ms ${key}`] = await day.evaluate(async (button, before) => {
    const box = document.querySelector("[data-conversation]");
    const first = () => Number(box.querySelector('[id^="message-"]').id.slice(8));
    const old = first();
    const began = performance.now();
    button.click();
    while (first() === old && performance.now() - began < 10000) await new Promise(requestAnimationFrame);
    await new Promise(requestAnimationFrame);
    const all = Math.round(performance.now() - began);
    const read = performance.getEntriesByType("resource").findLast(({ name }) => /session\?.*place=/.test(name));
    return before ? { all, asks: Math.round(read.startTime - began), hz: Math.round(read.duration) } : 0;
  }, was);
  await until("an older place is read", async () => (await reads()) < was - 500);

  // Keys: a section up and down, and the rail as a slider.
  await rail.focus();
  // Day after day, also over the ends of what is loaded, each one comes up to the reading line.
  for (let days = 0; days < 8; days++) {
    const here = await rail.getAttribute("aria-valuetext");
    await rail.press("PageDown");
    await until(`day ${days} after it`, async () => (await rail.getAttribute("aria-valuetext")) !== here);
  }
  await rail.press("Home");
  await until("the first word", async () => (await reads()) <= 2);
  await rail.press("End");
  await until("the end", async () => !(await newest.isVisible()));

  // Scrolling up reads on by itself, and the page does not grow without end.
  const grown = await list.evaluate(async (box) => {
    for (let round = 0; round < 400; round++) {
      box.scrollTop -= 500;
      await new Promise(requestAnimationFrame);
    }
    return box.querySelectorAll('[id^="message-"]').length;
  });
  assert.ok(grown > 60 && grown <= 350, `${grown} messages stand in the page`);

  // Dragging through all of it: what every picture took, and that the talk is there where the finger rests.
  const box = await rail.boundingBox();
  const frames = page.evaluate(
    () =>
      new Promise((done) => {
        const took = [];
        let before = performance.now();
        const end = before + 3000;
        const next = (now) => {
          took.push(now - before);
          before = now;
          if (now < end) requestAnimationFrame(next);
          else done(took.slice(2).sort((a, b) => a - b));
        };
        requestAnimationFrame(next);
      }),
  );
  if (touch) {
    await list.evaluate((node) => node.scrollBy(0, -40));
    await page.waitForTimeout(100);
  }
  const grip = touch ? await chat.locator("[data-time-grip]").boundingBox() : null;
  const x = grip ? grip.x + grip.width / 2 : box.x + box.width / 2;
  await page.mouse.move(x, grip ? grip.y + grip.height / 2 : box.y + box.height - 4);
  await page.mouse.down();
  for (let step = 0; step <= 100; step++) await page.mouse.move(x, box.y + box.height * (0.98 - step * 0.007));
  await picture("4-drag");
  const took = await frames;
  numbers[`drag ${key}`] = {
    pictures: Math.round((1000 * took.length) / took.reduce((sum, one) => sum + one, 0)),
    p95: Math.round(took[Math.floor(took.length * 0.95)] * 10) / 10,
    worst: Math.round(took.at(-1)),
  };
  const label = await chat.locator("[data-time-label]").textContent();
  await page.mouse.up();
  await until("the talk came to where the finger rested", async () => (await reads()) < 3500);
  assert.ok(label.trim().length > 5, "the label said where that is");
  await page.waitForTimeout(300);
  await picture("5-dragged");

  // Who only knows that it was on the Tuesday of last week finds it by the contents.
  await date.click();
  await dialog.waitFor();
  const entry = dialog.getByRole("button", { name: tuesday });
  if (!(await entry.count())) await dialog.getByRole("button", { name: "Next month", exact: true }).click();
  while (!(await entry.count())) await dialog.getByRole("button", { name: "Next month", exact: true }).click();
  await entry.first().click();
  await until("the teapot", () => chat.getByText(tuesday, { exact: true }).last().isVisible());
  await picture("6-tuesday");

  // The search shows the place while one types, tells how many there are, marks them on the rail and keeps the keyboard.
  await newest.click();
  await until("the end again", async () => !(await newest.isVisible()));
  if (touch) await openSearch(page);
  else {
    await heinzelComposer(page).focus();
    await page.keyboard.press("ControlOrMeta+f");
  }
  const search = chat.getByRole("search", { name: "Search Heinzel chats" });
  const field = search.getByLabel("Search messages");
  await field.waitFor();
  /** From the last letter to the first picture that tells how many there are. */
  const looksFor = (words) =>
    field.evaluate(async (input, typed) => {
      const status = input.form.querySelector('[role="status"]');
      const began = performance.now();
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(input, typed);
      input.dispatchEvent(new Event("input", { bubbles: true }));
      const said = () => input.form.getAttribute("aria-busy") === "false" && /\d|Nothing/.test(status.textContent);
      await new Promise(requestAnimationFrame);
      while (!said() && performance.now() - began < 10000) await new Promise(requestAnimationFrame);
      return Math.round(performance.now() - began);
    }, words);
  numbers[`search ms ${key}`] = [await looksFor("teapot")];
  await until("the one teapot", () => chat.getByText(tuesday, { exact: true }).last().isVisible());
  // "1 result" stands there for a moment, until the talk is at it.
  await until("the one of one", async () => (await search.getByRole("status").textContent()) === "1 of 1");
  for (const words of ["plum", "crumbs", "wall shelf", "e"]) numbers[`search ms ${key}`].push(await looksFor(words));
  numbers[`search ms ${key}`].push(await looksFor("boat after"));
  await until("the first of many", async () => /^1 of \d+$/.test(await search.getByRole("status").textContent()));
  assert.ok((await chat.locator("[data-time-mark]").count()) > 3, "they stand on the rail");
  await page.waitForTimeout(300);
  const first = await reads();
  await field.press("Enter");
  await field.press("Enter");
  await until("the third", async () => /^3 of /.test(await search.getByRole("status").textContent()));
  await until("an older one is read", async () => (await reads()) < first);
  assert.ok(await field.evaluate((node) => node === document.activeElement), "the keyboard stays with the search");
  await picture("7-search");
  await search.getByRole("button", { name: "Show as a list" }).click();
  await search.getByRole("button", { name: "Who, when and where" }).click();
  await picture("8-search-list");
  const searchFaults = await page.evaluate(async () => {
    const { violations } = await window.axe.run(document.querySelector('[role="search"]'));
    return violations.map(({ id, nodes }) => `${id}: ${nodes[0]?.html}`);
  });
  assert.deepEqual(searchFaults, [], "the search is for everybody");
  await field.press("Escape");
  await search.waitFor({ state: "detached" });
  await until("the keyboard is at the message that was found", () =>
    chat.getByText("Search result").evaluate((mark) => Boolean(document.activeElement?.contains(mark))),
  );

  // All Heinzels: one of them has a damaged record, and the search says so beside what it found.
  if (touch) await openSearch(page);
  else await page.keyboard.press("ControlOrMeta+f");
  await field.waitFor();
  await search.getByRole("button", { name: "Who, when and where" }).click();
  await search.getByRole("button", { name: "All Heinzels" }).click();
  await field.fill("teapot");
  await search.getByRole("button", { name: new RegExp(tuesday.slice(0, 15)) }).waitFor();
  assert.ok(await search.getByText("One chat is damaged and could not be searched").isVisible());
  await picture("9-search-all");
  assert.equal(
    await page.evaluate(() => document.documentElement.scrollWidth > innerWidth),
    false,
    "nothing is too wide",
  );
  await context.close();
}

try {
  for (const width of [390, 1280]) for (const scheme of ["light", "dark"]) await journey(width, scheme);
  assert.deepEqual(errors, []);
  process.stdout.write(`${JSON.stringify({ chatTime: "verified", engine, numbers })}\n`);
} catch (error) {
  const text = error instanceof Error ? (error.stack ?? error.message) : String(error);
  process.stderr.write(
    `${text.replaceAll(decodeURIComponent(token) || "-", "<redacted-session>")}\n${errors.join("\n")}\n${JSON.stringify(numbers)}\n`,
  );
  process.exitCode = 1;
} finally {
  await browser.close();
}
