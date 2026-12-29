// How long a new look takes until the last figure of the Heinzel has it, against a real hz: by its chat, a card, the
// editor and Undo, five times each, in the window where it was done, a second one and a second browser of a phone's size, and
// in the chat of another Heinzel, where Helmi stands in a row below the answer that changed it.
// A press counts from the press. In a chat hz makes the change: it counts from the moment that hz has it in its record.
// Usage: node e2e/look-times.mjs LINK SESSION chromium|webkit; HZ_LOOK_PICTURES: a folder for pictures.
import assert from "node:assert/strict";
import { mkdirSync, writeFileSync } from "node:fs";
import { chromium, webkit } from "playwright-core";
import { heinzelComposer, openAppWithSetupClosed, pressOnCard } from "./chat-ready.mjs";
import { measured, pace, restAndTime } from "./pace.mjs";
import { scaled } from "./timing.mjs";

const [link, session, engine = "chromium"] = process.argv.slice(2);
const hz = new URL(link);
const token = decodeURIComponent(/(?:^#|&)token=([^&]+)/.exec(hz.hash)?.[1] ?? "");
const pictures = process.env.HZ_LOOK_PICTURES;
if (pictures) mkdirSync(pictures, { recursive: true });
const ROUNDS = 5;
/** At rest the last figure is to be new within this, in every window, on a person's Mac (`pace.mjs`). */
const MOST_MS = 500;
const FILL = {
  green: "#43A047",
  teal: "#1F9488",
  blue: "#1E88E5",
  purple: "#8E5BD8",
  rust: "#B5532F",
  ochre: "#B7841C",
};

/** In each page, from its first moment: what hat all figures of the Heinzel wear, and when that became another one. */
function record(fill) {
  window.hzHats = [];
  window.hzWords = [];
  let [hats, words] = ["", ""];
  const look = () => {
    if (!document.body) return;
    const worn = [...document.querySelectorAll("svg[data-view][data-shirt=rose]")]
      // A card that still asks shows both looks, today's and the wished one.
      .filter((one) => one.checkVisibility() && !one.closest("[data-asks-you]"))
      .map((one) =>
        one.querySelector(`[fill="${fill[one.dataset.hat]}"]`) ? one.dataset.hat : `${one.dataset.hat} not drawn`,
      );
    const now = `${worn.length ? [...new Set(worn)].sort().join("+") : "none"}`;
    if (now !== hats) window.hzHats.push([Date.now(), now, worn.length]);
    hats = now;
    const said = String([...document.querySelectorAll("[data-message-speaker=heinzel]")].at(-1)?.textContent ?? "");
    if (said !== words) window.hzWords.push([Date.now(), said]);
    words = said;
  };
  setInterval(look, 10);
  document.addEventListener("click", () => (window.hzClicked = Date.now()), true);
}

const browser = await { chromium, webkit }[engine].launch({ headless: true });
const errors = [];
const open = async (context, path) => {
  const page = await context.newPage();
  page.setDefaultTimeout(scaled(20_000));
  page.on("pageerror", (error) => errors.push(String(error)));
  await page.addInitScript(record, FILL);
  const url = new URL(link);
  [url.pathname, url.search = ""] = path.split("?");
  await openAppWithSetupClosed(page, url);
  return page;
};
const ask = async (path, body) => {
  const headers = { Authorization: `Bearer ${token}`, "Content-Type": "application/json" };
  const sent = body && { method: "POST", body: JSON.stringify({ session_id: session, ...body }) };
  const answer = await fetch(`${hz.origin}/api/heinzel/${path}`, { headers, ...sent });
  assert.equal(answer.status, 200, `${path}: ${answer.status}`);
  return answer.json();
};
const pause = (ms) => new Promise((done) => setTimeout(done, ms));

/** From `began` until all figures of the page wear this hat for good; an old one that comes back counts, too. */
async function newAfter(page, hat, began) {
  await page.waitForFunction((wanted) => window.hzHats.at(-1)?.[1] === wanted, hat, { polling: 20 });
  const log = await page.evaluate(() => window.hzHats);
  return Math.max(0, log.at(-1)[0] - began);
}

const took = {};
try {
  const desk = await browser.newContext({ serviceWorkers: "block", viewport: { width: 1280, height: 900 } });
  const small = await browser.newContext({
    ...{ serviceWorkers: "block", viewport: { width: 390, height: 844 }, hasTouch: true },
    ...(engine === "chromium" && { isMobile: true }),
  });
  const mine = await open(desk, `/heinzel/${session}?chat=${session}`);
  const windows = {
    "same window": mine,
    "second window": await open(desk, `/heinzel/${session}`),
    "second browser": await open(small, `/heinzel/${session}`),
  };
  // Fritz has changed Helmi once, so his answer shows its figure too.
  const { session_id: fritz } = await ask("new-chat", { session_id: undefined, request_id: "fritz", name: "Fritz" });
  const other = await open(desk, `/heinzel/${fritz}?chat=${fritz}`);
  const toFritz = heinzelComposer(other);
  await toFritz.fill('call heinzel_change with {"name": "Helmi", "look": {"trousers": "black"}}');
  await toFritz.press("Enter");
  const row = other.getByRole("listitem").filter({ has: other.getByRole("button", { name: /^Undo/ }) });
  await row.locator("svg[data-shirt=rose]").waitFor();
  windows["chat of another one"] = other;
  const main = mine.getByRole("main");
  const composer = heinzelComposer(mine);
  const clicked = () => mine.evaluate(() => window.hzClicked);
  let asked = 0;
  /** Each way to another hat; it gives back when that began. */
  const ways = {
    chat: async (hat) => {
      const from = await mine.evaluate(() => Date.now());
      await composer.fill(`make it ${hat}`);
      await composer.press("Enter");
      await mine.waitForFunction(
        (since) => window.hzWords.some(([at, words]) => at > since && words.includes("looks different now")),
        from,
        { polling: 20 },
      );
      const [{ at }] = (await ask(`changes?session_id=${session}`)).changes;
      return Date.parse(at);
    },
    card: async (hat) => {
      // Words that came with a link: the person did not type them here, so hz asks.
      asked += 1;
      const request_id = `link-${asked}`;
      await ask("chat", { request_id, message: `make it ${hat}` });
      await ask("answer-chat", { request_id });
      const yes = mine.getByRole("button", { name: "Change Helmi", exact: true });
      await pressOnCard(yes);
      return clicked();
    },
    editor: async (hat) => {
      const change = main.getByRole("button", { name: "Change the look", exact: true });
      if (await change.isVisible()) await change.click();
      const one = main.getByRole("radio", { name: `${hat[0].toUpperCase()}${hat.slice(1)}`, exact: true }).first();
      await one.scrollIntoViewIfNeeded();
      await one.click();
      return clicked();
    },
    undo: async () => {
      const undo = mine.locator("[data-message-speaker=heinzel]").getByRole("button", { name: /^Undo/ }).last();
      await undo.scrollIntoViewIfNeeded();
      await undo.click();
      return clicked();
    },
  };
  const go = async (way, hat) => {
    // At rest: what the last change made the windows read is there.
    await restAndTime(1_500);
    const began = await ways[way](hat);
    const all = await Promise.all(
      Object.entries(windows).map(async ([where, page]) => [where, await newAfter(page, hat, began)]),
    );
    await pause(700); // and nothing old comes back
    for (const [where, page] of Object.entries(windows)) {
      const [, now, figures] = await page.evaluate(() => window.hzHats.at(-1));
      assert.equal(now, hat, `${way}: ${where} went back`);
      assert.ok(figures > 0, `${way}: no figure in the ${where}`);
    }
    for (const [where] of all) {
      took[way] ??= {};
      took[way][where] ??= [];
      took[way][where].push(await newAfter(windows[where], hat, began));
    }
  };
  for (const page of Object.values(windows)) await newAfter(page, "green", 0);
  for (let round = 0; round < ROUNDS; round += 1) {
    await go("card", "ochre");
    await go("editor", "teal");
    await go("chat", round % 2 ? "purple" : "blue");
    if (pictures && !round)
      for (const [where, page] of Object.entries(windows))
        await page.screenshot({ path: `${pictures}/chat-${where.replace(" ", "-")}-${engine}.png` });
    await go("undo", "teal");
  }
  assert.deepEqual(errors, []);
  if (pictures) writeFileSync(`${pictures}/took-${engine}.json`, JSON.stringify(took));
  console.log(JSON.stringify(took));
  const middle = (some) => some.toSorted((a, b) => a - b)[Math.floor(some.length / 2)];
  for (const [way, by] of Object.entries(took))
    for (const [where, times] of Object.entries(by))
      assert.ok(
        middle(times) <= scaled(MOST_MS) * pace(),
        `${way}, ${where}: ${times} ms, on a machine of ${JSON.stringify(measured())}`,
      );
} catch (error) {
  if (pictures)
    for (const [at, page] of browser
      .contexts()
      .flatMap((one) => one.pages())
      .entries())
      await page.screenshot({ path: `${pictures}/failed-${at}-${engine}.png` }).catch(() => {});
  process.stderr.write(
    `${JSON.stringify(took)}\n${String(error?.stack ?? error).replaceAll(token, "<redacted-session>")}\n`,
  );
  process.exitCode = 1;
} finally {
  await browser.close();
}
