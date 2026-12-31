// What a Heinzel does shows in the chat while it does it, against a real isolated `hz ui` with a scripted model
// (tests/e2e/web_while_it_works_test.py): its words and its steps in their order, each step one press away, the same in
// a second window and after a reload, and in the answer afterwards.
// argv: the app's URL, the browser, and the made-up key that nothing may show. HZ_WHILE_IT_WORKS_PICTURES: a folder for pictures, in light and dark.
import assert from "node:assert/strict";
import { readFileSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";
import { chromium, webkit } from "playwright-core";
import {
  heinzelComposer,
  openAppWithSetupClosed,
  openOrCreateHeinzel,
  reportJourneyFailure,
  toChat,
} from "./chat-ready.mjs";
import { scaled } from "./timing.mjs";

const require = createRequire(import.meta.url);
const [address, engine, key] = process.argv.slice(2);
const url = new URL(address);
const token = /(?:^#|&)token=([^&]+)/.exec(url.hash)?.[1] ?? "";
url.pathname = "/doctor";
const { HZ_WHILE_IT_WORKS_PICTURES: pictures, HZ_WHILE_IT_WORKS_GATES: gates } = process.env;
/** Commands only run on a Mac; theirs is this folder. */
const files = process.platform === "darwin" && `${gates}/files`;
const axe = readFileSync(require.resolve("axe-core/axe.min.js"), "utf8");
const [TRAVEL, COUNTED] = ["Your day in Porto stands", "All is counted"];
/** Lets the scripted turn go on: it waits until this browser has looked. */
const looked = (gate) => writeFileSync(`${gates}/${gate}`, "");

const chatOf = (page) => page.getByRole("complementary", { name: "Chat" });
/** The words and the steps of the newest answer: all of them, and one line that folds some. */
const didOf = (page) => page.locator("[data-did]").last();
/** Each sentence, line and step of it that can be read, in the order in which they stand. */
const told = (page) => didOf(page).locator("p, button, li").allTextContents();
const lineOf = (page) => page.locator("[data-working-line]");
const group = (page, name) => didOf(page).getByRole("button", { name, exact: typeof name === "string" });
const row = (page, name) => didOf(page).locator('[data-steps="open"] li').getByRole("button", { name });
/** Only the newest message can answer this turn; the next viewport reuses the same chat and asks again. */
const answer = (page, text) =>
  chatOf(page)
    .locator("[data-message-speaker]")
    .last()
    .and(page.locator('[data-message-speaker="heinzel"]'))
    .filter({ hasText: text });
const waits = { timeout: scaled(20_000) };
/** Where something stands in the window, from its upper edge. */
const topOf = async (part) => (await part.boundingBox()).y;
/** How much of the talk lies below what is shown of it. */
const below = (page) =>
  page.evaluate(() => {
    const talk = document.querySelector("[data-conversation]");
    return talk.scrollHeight - talk.clientHeight - talk.scrollTop;
  });

async function accessible(page) {
  // A card that an answer has just moved takes no press for half a second and is dimmed (lib/steadyPress.ts).
  await page.waitForFunction(() => !document.querySelector("[data-rests]"), null, waits);
  await page.evaluate(axe);
  const violations = await page.evaluate(async () => {
    const found = await window.axe.run(document.querySelector('[aria-label="Chat"]'), {
      runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"] },
    });
    return found.violations.map((item) => `${item.id}: ${item.nodes.map((n) => n.target.join(" ")).join("; ")}`);
  });
  assert.deepEqual(violations, []);
}

/** Every reply of hz, looked through for the made-up key; a stream is read once it has ended. */
function listens(context) {
  const heard = { replies: 0, with: [], reading: [] };
  context.on("response", (response) => {
    if (!new URL(response.url()).pathname.startsWith("/api/")) return;
    const read = response.text().then(
      (text) => {
        heard.replies += 1;
        if (text.includes(key)) heard.with.push(new URL(response.url()).pathname);
      },
      () => {}, // the window was closed or loaded anew meanwhile
    );
    heard.reading.push(read);
  });
  return heard;
}

/** Nothing on the page moves or is drawn from a stranger's words, and no key stands on it. */
async function harmless(page) {
  assert.notEqual(await page.title(), "ran");
  assert.equal(await page.locator('img[src="x"]').count(), 0);
  assert.ok(!(await page.content()).includes(key), "no key on the page");
}

async function journey(page, width) {
  const phone = width < 700;
  const picture = async (name) => {
    if (!pictures) return;
    for (const colorScheme of ["dark", "light"]) {
      await page.emulateMedia({ colorScheme });
      await page.waitForFunction(
        (dark) => document.documentElement.classList.contains("dark") === dark,
        colorScheme === "dark",
      );
      await page.waitForTimeout(200);
      await page.screenshot({ path: `${pictures}/${name}-${engine}-${width}-${colorScheme}.png` });
    }
  };
  const send = chatOf(page).getByRole("button", { name: "Send", exact: true });

  // Its words and the first step, while it thinks about the next one.
  await openAppWithSetupClosed(page, url);
  await openOrCreateHeinzel(page, "Plan my day in Porto.");
  await send.click();
  await group(page, "1 web search").waitFor(waits);
  const first = ["I look at the timetable first.", "1 web search"];
  assert.deepEqual(await told(page), first);
  await lineOf(page)
    .getByText(/^\d+:\d\d · thinks …$/)
    .waitFor(waits);
  assert.equal(await lineOf(page).getByRole("button").count(), 0, "nothing runs that one could stop");
  await picture("thinks");
  await page.waitForTimeout(3300); // long enough to be told as thinking; hz's own clock measures it
  looked("thinks");

  // A page is read. The group opens where it stands, by the keyboard, and the step that runs says so.
  const pages = group(page, "2 pages read, 1 step still running");
  await pages.waitFor(waits);
  await lineOf(page).getByText("reads trains.fixture.net").waitFor(waits);
  await picture("running");
  if (phone) assert.ok((await pages.boundingBox()).height >= 44, "a line of steps is as high as a finger needs");
  await pages.focus();
  await page.keyboard.press("Enter");
  await row(page, /Read a page.*Worked/).waitFor(waits);
  await row(page, /Read a page.*Still at it/).click();
  await didOf(page).getByText("Not back yet.").waitFor(waits);
  await picture("running-opened");
  await accessible(page);

  // Another window, and one that is loaded anew, show the same.
  const folded = [...first, "Found it. I open two of the pages.", "2 pages read, 1 step still running"];
  const other = await page.context().newPage();
  await other.goto(page.url());
  await other.locator("#splash").waitFor({ state: "hidden" });
  await toChat(other);
  await group(other, "2 pages read, 1 step still running").waitFor(waits);
  assert.deepEqual(await told(other), folded);
  await lineOf(other).getByText("reads trains.fixture.net").waitFor(waits);
  // Words written there go to the answer that runs, as in the window that asked. It reads them at its next step.
  await heinzelComposer(other).fill("And a quiet place for lunch.");
  await heinzelComposer(other).press("Enter");
  const waiting = chatOf(other).getByText("Will be read at the next step");
  await waiting.waitFor(waits);
  assert.equal(await heinzelComposer(other).inputValue(), "");
  if (pictures) await other.screenshot({ path: `${pictures}/second-window-${engine}-${width}.png` });
  await page.reload();
  await page.locator("#splash").waitFor({ state: "hidden" });
  await toChat(page);
  await pages.waitFor(waits);
  assert.deepEqual(await told(page), folded);
  await picture("reloaded");
  await pages.focus();
  await page.keyboard.press("Enter");
  await row(page, /Read a page.*Worked/).waitFor(waits);
  await row(page, /Read a page.*Still at it/).click();
  await didOf(page).getByText("Not back yet.").waitFor(waits);
  await pages.focus();
  const stands = await topOf(pages);

  // The opened page's details and row load independently. Both show the result before the next tool can run.
  const gardenGate = row(page, /^Open the garden gate/);
  looked("page");
  const openedPage = didOf(page).locator('[data-steps="open"] li').filter({ hasText: "https://trains.fixture.net/2" });
  await openedPage.getByRole("button", { name: /Read a page.*Worked/ }).waitFor(waits);
  await openedPage.getByText(/^hz keeps no words from an answer that searched the web/).waitFor(waits);
  await openedPage.getByText("Not back yet.").waitFor({ state: "detached", ...waits });
  assert.equal(await gardenGate.count(), 0, "the next tool is still gated");
  looked("page-read");

  // The answer comes: what was opened stays open and where it is, and the keyboard stays where it was.
  const readName = "2 pages read, 1 tool used, 1 step did not work";
  const read = group(page, readName);
  await read.waitFor(waits);
  await gardenGate.filter({ hasText: "Not done" }).waitFor(waits);
  await group(page, "1 question to you").waitFor(waits);
  await lineOf(page).getByText("thinks …").waitFor(waits); // only the window that asked hears that it is written
  await group(other, readName).waitFor(waits);
  await group(other, "1 question to you").waitFor(waits); // it asks hz on its own beat
  await waiting.waitFor({ state: "detached", ...waits });
  const moved = Math.abs((await topOf(read)) - stands);
  assert.ok(moved <= 2, `what was opened stays where it is while more comes, but moved ${moved} px`);
  if (phone) assert.ok((await below(page)) > 0, "the talk has grown past the edge of the window");
  assert.equal(await answer(page, TRAVEL).locator("[data-answer-foot]").count(), 0, "the answer is still gated");
  const [before, theirs] = [await told(page), await told(other)];
  await picture("written");
  looked("answer");
  await answer(page, TRAVEL).locator("[data-answer-foot]").waitFor(waits);
  await lineOf(page).waitFor({ state: "detached", ...waits });
  assert.deepEqual(await told(page), before, "nothing of it changes when the answer comes");
  assert.equal(await read.getAttribute("aria-expanded"), "true");
  assert.ok(await read.evaluate((node) => node === document.activeElement), "the keyboard stays on the line");
  assert.match(before.join("|"), /\|Thought for \d+ seconds\|.*Read a page.*Open the garden gate.*Not done/);
  await picture("done-opened");
  await read.press("Enter");
  await picture("done");
  await answer(other, TRAVEL).locator("[data-answer-foot]").waitFor(waits);
  assert.deepEqual(await told(other), theirs);
  await other.close();

  // After a web search hz keeps no words, but it says what was searched for; a question says where its card is.
  await group(page, "1 web search").click();
  await row(page, /^Search the web/).click();
  await didOf(page).getByText("Searched for “trains Lisbon Porto” with Anthropic; 7 results.").waitFor(waits);
  await didOf(page)
    .getByText(/^hz keeps no words from an answer that searched the web/)
    .waitFor(waits);
  await picture("search-opened");
  await group(page, "1 web search").click();
  await group(page, "1 question to you").click();
  await row(page, /Asked for your yes/).click();
  await didOf(page).getByText("Its card stands below in this chat.").waitFor(waits);
  await picture("question-opened");
  await group(page, "1 question to you").click();
  await harmless(page);

  // An answer without the web: what went in and what came back, and no key in either.
  await heinzelComposer(page).fill("Please count again.");
  await send.click();
  await didOf(page).getByText("First the count.").waitFor(waits);
  await (files ? commands(page, picture) : look(page));
  await lineOf(page).getByText("writes the answer").waitFor(waits);
  looked("answer");
  await lineOf(page).waitFor({ state: "detached", ...waits });
  await answer(page, COUNTED).locator("[data-answer-foot]").waitFor(waits);
  await harmless(page);
  await accessible(page);
}

/** Without commands: a tool that is opened while it runs. */
async function look(page) {
  // It looks three times. Its words before the second begin a new group, and the third goes into that one.
  const [one, two] = ["1 tool used, 1 step still running", "2 tools used, 1 step still running"];
  for (const [at, name] of [one, one, two].entries()) {
    if (at === 1) await didOf(page).getByText("Then the list, and an eye on it.").waitFor(waits);
    await group(page, name).waitFor(waits);
    if (at === 0) {
      await group(page, name).click();
      await row(page, /Still at it/).click();
      await didOf(page).getByText("Not back yet.").waitFor(waits);
      looked("garden");
      await didOf(page).getByText("The roses are fine.").waitFor(waits);
      await didOf(page).getByText("hz hides what looks like a key or a password.").waitFor(waits);
    } else looked("garden");
  }
}

/** The last line in the box of what a command prints, and whether a person sees it: in the box, and in the talk. */
const newest = (printed) =>
  printed.evaluate((box) => {
    const text = box.firstChild;
    const from = text.data.trimEnd().lastIndexOf("\n") + 1;
    const line = document.createRange();
    line.setStart(text, from);
    line.setEnd(text, text.data.trimEnd().length);
    const [at, inner, talk] = [line, box, box.closest("[data-conversation]")].map((each) =>
      each.getBoundingClientRect(),
    );
    const inside = ({ top, bottom }) => at.top >= top - 1 && at.bottom <= bottom + 1;
    return { line: line.toString(), lines: text.data.split("\n").length, seen: inside(inner) && inside(talk) };
  });
/** The same once the box has more than so many lines. */
async function after(page, printed, lines) {
  await page.waitForFunction(
    ([node, most]) => node.textContent.split("\n").length > most,
    [await printed.elementHandle(), lines],
    waits,
  );
  return newest(printed);
}

/** With them: the output grows as it is printed, one did not work, and one runs beside the answer until it is stopped. */
async function commands(page, picture) {
  const running = group(page, "1 command run, 1 step still running");
  await running.waitFor(waits);
  await lineOf(page).getByText("runs “Count the pages”").waitFor(waits);
  await running.click();
  await row(page, /^Run commands on this Mac/).click();
  const printed = didOf(page).getByRole("region", { name: "What it printed" });
  await printed.getByText(/line 1 of the count/).waitFor(waits);
  // More lines than the box holds: the newest is in view, unless the person scrolled up in the box to read.
  const grown = await after(page, printed, 25);
  assert.ok(grown.seen, `the newest line is in view: ${JSON.stringify(grown)}`);
  await picture("command-grows");
  await printed.evaluate((box) => box.scrollTo(0, 40));
  const more = await after(page, printed, (await newest(printed)).lines);
  assert.ok(!more.seen, "the box stays where the person reads in it");
  assert.equal(await printed.evaluate((box) => box.scrollTop), 40);
  await printed.evaluate((box) => box.scrollTo(0, box.scrollHeight));
  assert.ok((await after(page, printed, more.lines)).seen, "and goes along again from its end");

  // The line of now is opened and folded again: what was opened above it stays in its place while more steps come.
  const now = lineOf(page)
    .getByRole("button", { name: /running task|runs “Count the pages”/ })
    .first();
  await now.click();
  await lineOf(page).getByRole("button", { name: /^Stop/ }).first().waitFor(waits);
  await now.click();
  const step = row(page, /^Run commands on this Mac/).first();
  await page.waitForTimeout(300);
  const stands = await topOf(step);
  writeFileSync(`${files}/go`, "");

  await group(page, "2 commands run, 1 tool used, 1 step did not work, 1 step still running").waitFor(waits);
  const moved = Math.abs((await topOf(step)) - stands);
  assert.ok(moved <= 2, `an opened step stays in its place after a look at what runs, but moved ${moved} px`);
  // It is over: opened anew, it shows the last lines.
  await step.click();
  await step.click();
  await didOf(page).getByRole("region", { name: "What it printed" }).waitFor(waits);
  assert.ok((await newest(printed)).seen, "a finished command opens at its last line");
  await picture("command-failed");
  await group(page, /^2 commands run/).click();
  await row(page, /Open the list/).click();
  await didOf(page).getByText("api_key=[hidden]").first().waitFor(waits);
  await didOf(page).getByText("hz hides what looks like a key or a password.").first().waitFor(waits);
  await picture("command-failed-opened");

  const beside = lineOf(page).getByRole("button", { name: /1 running task$/ });
  await beside.click();
  await picture("beside-opened");
  await lineOf(page).getByRole("button", { name: "Stop: Keep an eye on it" }).click();
  await lineOf(page)
    .getByText("1 running task")
    .waitFor({ state: "detached", timeout: scaled(20_000) });
  await row(page, /Keep an eye on it.*Stopped by you/).waitFor(waits);
  looked("garden");
}

const browser = await (engine === "webkit" ? webkit : chromium).launch({ headless: true });
let page;
const heard = [];
try {
  for (const width of [1280, 390]) {
    const phone = width < 700;
    const context = await browser.newContext({
      serviceWorkers: "block",
      viewport: { width, height: phone ? 844 : 860 },
      ...(phone ? { hasTouch: true, isMobile: true } : {}),
    });
    const replies = listens(context);
    page = await context.newPage();
    page.setDefaultTimeout(scaled(30_000));
    const errors = [];
    page.on("pageerror", (error) => errors.push(String(error)));
    await journey(page, width);
    assert.deepEqual(errors, []);
    await Promise.race([Promise.all(replies.reading), new Promise((done) => setTimeout(done, 5000))]);
    assert.ok(replies.replies > 20, `only ${replies.replies} replies were read`);
    assert.deepEqual(replies.with, [], "no reply of hz holds the key");
    heard.push(replies.replies);
    await context.close();
  }
  process.stdout.write(`${JSON.stringify({ whileItWorks: "verified", heard })}\n`);
} catch (error) {
  if (pictures) await page.screenshot({ path: `${pictures}/failed-${engine}.png` }).catch(() => {});
  await reportJourneyFailure(page, token, error);
} finally {
  await browser.close();
}
