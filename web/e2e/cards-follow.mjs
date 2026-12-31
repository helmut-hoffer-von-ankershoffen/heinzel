// What a hand pulls comes along, in real Chromium and WebKit on a phone and a desk, with a finger and the mouse: a card
// on Today, the pages inside a card first, a question that waits, the left menu and the chat's top row. Let go far enough
// or thrown it goes away as its X does; less, and it springs back. Up and down still scrolls, and a pull marks no text.
// The whole app with made-up answers. WebKit takes no real finger from Playwright: there the events of one are sent, and
// what the browser itself does with a finger (scrolling) is walked in Chromium. Usage: node e2e/cards-follow.mjs
// [PICTURES]; HZ_FOLLOW_ONLY=chromium-390-touch walks one. Prints one JSON line.
import assert from "node:assert/strict";
import { mkdirSync } from "node:fs";
import { chromium, webkit } from "playwright-core";
import { backToPage } from "./chat-ready.mjs";
import { scaled } from "./timing.mjs";
import { journeyServer, warmJourney } from "./vite-server.mjs";

const pictures = process.argv[2];
const only = process.env.HZ_FOLLOW_ONLY;
if (pictures) mkdirSync(pictures, { recursive: true });
const server = await journeyServer("cards-follow");
await server.listen();
const root = server.resolvedUrls.local[0].replace(/\/$/, "");
const result = { walked: [], errors: [] };

/** A hand: `down`, `to` and `up`, with the mouse or a finger. */
async function hand(page, engine, touch) {
  if (!touch)
    return {
      down: async (x, y) => {
        await page.mouse.move(x, y);
        await page.mouse.down();
      },
      to: (x, y) => page.mouse.move(x, y),
      up: () => page.mouse.up(),
    };
  if (engine === "chromium") {
    const session = await page.context().newCDPSession(page);
    const send = (type, touchPoints) => session.send("Input.dispatchTouchEvent", { type, touchPoints });
    return {
      down: (x, y) => send("touchStart", [{ x, y }]),
      to: (x, y) => send("touchMove", [{ x, y }]),
      up: () => send("touchEnd", []),
    };
  }
  let last = [0, 0];
  const send = (type, x, y) => {
    last = [x, y];
    return page.evaluate(
      ([type, clientX, clientY]) => {
        if (type === "pointerdown") globalThis.held = document.elementFromPoint(clientX, clientY);
        globalThis.held.dispatchEvent(
          new PointerEvent(type, {
            ...{
              bubbles: true,
              cancelable: true,
              composed: true,
              isPrimary: true,
              pointerId: 77,
              pointerType: "touch",
            },
            ...{ clientX, clientY, button: type === "pointermove" ? -1 : 0, buttons: type === "pointerup" ? 0 : 1 },
          }),
        );
      },
      [type, x, y],
    );
  };
  return {
    down: (x, y) => send("pointerdown", x, y),
    to: (x, y) => send("pointermove", x, y),
    up: () => send("pointerup", ...last),
  };
}

async function walk(browser, engine, width, touch, still = false) {
  const name = `${engine}-${width}-${touch ? "touch" : "mouse"}${still ? "-still" : ""}`;
  if (only && only !== name) return;
  const phone = width < 700;
  const context = await browser.newContext({
    viewport: { width, height: phone ? 844 : 900 },
    reducedMotion: still ? "reduce" : "no-preference",
    ...(touch ? { hasTouch: true, isMobile: phone } : {}),
  });
  const page = await context.newPage();
  page.setDefaultTimeout(scaled(10_000));
  page.on("pageerror", (error) => result.errors.push(`${name}: ${error}`));
  // A sent finger is no pointer the browser knows, so it can't be held on to.
  if (touch && engine === "webkit")
    await page.addInitScript(() => {
      // From then on the hand is told to the element that took it, also when what was pressed has gone.
      Element.prototype.setPointerCapture = function () {
        globalThis.held = this;
      };
    });
  await page.goto(`${root}/e2e/cards-follow.html`);
  const { down, to, up } = await hand(page, engine, touch);
  const shot = async (state) => {
    if (pictures) await page.screenshot({ path: `${pictures}/${name}-${state}.png` });
  };
  const card = (id) => page.locator(`[data-widget="made:${id}"]`);
  const garden = card("garden");
  const weather = card("weather");
  const left = async (item) => (await item.boundingBox()).x;
  /** What was asked of hz since the last time; which page of a card shows is remembered, and nothing else is meant. */
  const asked = async () =>
    (await page.evaluate(() => globalThis.hz.asked.splice(0))).filter((path) => !path.includes("/system/ui/select"));
  const marked = () => page.evaluate(() => String(getSelection()));
  /** Waits until it stands `by` pixels from `home`, as the hand has it. */
  const stands = async (item, home, by, why) => {
    const until = Date.now() + scaled(5000);
    let at = await left(item);
    while (Math.abs(at - home - by) > 1.5 && Date.now() < until) {
      await page.waitForTimeout(20);
      at = await left(item);
    }
    assert.ok(Math.abs(at - home - by) <= 1.5, `${name}: ${why}: ${at - home}, not ${by}`);
  };
  /** Pulls from a point in steps and holds it there; `rests` makes sure it is no throw. */
  const pull = async ([x, y], ...ways) => {
    await down(x, y);
    let [fromX, fromY] = [x, y];
    for (const [acrossTo, downTo] of ways) {
      const [goalX, goalY] = [x + acrossTo, y + downTo];
      for (let step = 1; step <= 8; step += 1)
        await to(fromX + ((goalX - fromX) * step) / 8, fromY + ((goalY - fromY) * step) / 8);
      [fromX, fromY] = [goalX, goalY];
    }
  };
  const rests = async () => {
    await page.waitForTimeout(150);
    await up();
  };
  /** In the middle of the words of a card. */
  const words = async (item, text) => {
    const line = item.getByText(text);
    await line.scrollIntoViewIfNeeded();
    const box = await line.boundingBox();
    return [box.x + Math.min(box.width, 300) * 0.5, box.y + Math.min(box.height, 20) * 0.5];
  };
  const undo = page.getByRole("status").filter({ hasText: "Hidden." }).getByRole("button", { name: "Undo" });

  await garden.waitFor();
  await page.getByRole("region", { name: "Pip asks for more access" }).first().waitFor();
  await page.evaluate(() => document.fonts.ready);
  await shot("today");
  await asked();

  // A card on Today: it comes along, springs back, and goes away as its X does.
  const wide = (await garden.boundingBox()).width;
  let from = await words(garden, "The plums are ripe");
  const home = await left(garden);
  await pull(from, [-60, 4]);
  await stands(garden, home, -60, "a card comes along with the hand");
  assert.equal(await marked(), "", `${name}: a pull marks no text`);
  await shot("card-pulled");
  await rests();
  await stands(garden, home, 0, "a short pull springs back");
  await pull(from, [-wide * 0.6, 0], [-20, 0]);
  await rests();
  await stands(garden, home, 0, "pulled back to its place it stays");
  assert.deepEqual(await asked(), [], `${name}: nothing was hidden so far`);

  for (const way of [-1, 1]) {
    await pull(from, [way * wide * 0.45, 0]);
    await stands(garden, home, way * wide * 0.45, "a long pull");
    await rests();
    await garden.waitFor({ state: "detached" });
    assert.deepEqual(await asked(), ["/api/system/ui/hide?item=made%3Agarden&slot=today"], `${name}: as its X does`);
    await undo.waitFor();
    if (way > 0) await shot("card-gone");
    await undo.click();
    await garden.waitFor();
    await stands(garden, home, 0, "Undo brings it back to its place");
    assert.deepEqual(await asked(), ["/api/system/ui/show?item=made%3Agarden&slot=today"]);
    from = await words(garden, "The plums are ripe");
  }

  // A throw is short and quick. A busy computer may send it late; then it springs back and is tried again.
  await page.evaluate(() => {
    for (const type of ["pointerdown", "pointerup"])
      window.addEventListener(type, ({ timeStamp }) => Object.assign(globalThis, { [type]: timeStamp }), true);
  });
  let thrown = false;
  for (let tries = 0; tries < 12 && !thrown; tries += 1) {
    await down(...from);
    await to(from[0] + 25, from[1]);
    await to(from[0] + 60, from[1]);
    await up();
    const quick = await page.evaluate(() => globalThis.pointerup - globalThis.pointerdown < 75);
    if (quick) await garden.waitFor({ state: "detached" });
    else await page.waitForTimeout(500);
    thrown = (await garden.count()) === 0;
  }
  assert.ok(thrown, `${name}: this computer never got a throw through in time`);
  await undo.click();
  await garden.waitFor();
  await asked();

  // What can't be hidden comes back by itself.
  from = await words(garden, "The plums are ripe");
  await page.evaluate(() => Object.assign(globalThis.hz, { refuse: true }));
  await pull(from, [-wide * 0.5, 0]);
  await rests();
  await page.waitForFunction(() => globalThis.hz.asked.length > 0);
  await stands(garden, home, 0, "a card that could not be hidden comes back");
  await page.waitForFunction(
    () => getComputedStyle(document.querySelector('[data-widget="made:garden"]')).opacity === "1",
  );
  await page.evaluate(() => Object.assign(globalThis.hz, { refuse: false }));
  await asked();

  // Its buttons are pressed, not pulled.
  const x = await garden.getByRole("button", { name: "Hide The garden" }).boundingBox();
  await pull([x.x + x.width / 2, x.y + x.height / 2], [-wide * 0.5, 0]);
  await stands(garden, home, 0, "a button takes no hold of the card");
  await rests();
  assert.deepEqual(await asked(), []);

  // Up and down: a finger scrolls the page, whatever it does afterwards; the mouse moves and marks nothing.
  const scroller = page.locator(phone ? ".workspace-scroll" : "#content");
  const top = () => scroller.evaluate((element) => element.scrollTop);
  from = await words(garden, "The plums are ripe");
  if (touch && engine === "chromium") {
    const before = await top();
    const room = await scroller.evaluate((element) => element.scrollHeight - element.clientHeight - element.scrollTop);
    const way = room > 60 ? -1 : 1;
    await pull(from, [0, way * 80], [-120, way * 80]);
    if (room > 60 || before > 60)
      await page.waitForFunction(
        ([selector, was]) => Math.abs(document.querySelector(selector).scrollTop - was) > 30,
        [phone ? ".workspace-scroll" : "#content", before],
      );
    await stands(garden, home, 0, "a scroll stays a scroll to its end");
    await rests();
    // At the top of the page it pulls the page down, also from a card (lib/pullToRefresh.ts); let go early, nothing is read.
    await scroller.evaluate((element) => element.scrollTo({ top: 0, behavior: "instant" }));
    const line = await page.getByRole("main").getByText("Reads your calendars").boundingBox();
    const spot = [line.x + 40, line.y + line.height / 2];
    await pull(spot, [0, 80]);
    await page.locator("[data-pull-sign] [data-follows]").waitFor({ state: "attached" });
    await shot("page-pulled");
    await to(...spot);
    await rests();
    await page.locator("[data-pull-sign] [data-follows]").waitFor({ state: "detached" });
    assert.equal(await page.locator("[data-pull-sign]").getAttribute("data-pull-sign"), "rest");
  } else if (!touch) {
    await pull(from, [3, 60], [-120, 60]);
    await stands(garden, home, 0, "pulled down it stays");
    assert.equal(await marked(), "", `${name}: a pull down marks no text`);
    await rests();
    await page.mouse.dblclick(...from);
    assert.match(await marked(), /^\w+\s?$/, `${name}: a double click marks a word`);
    await page.mouse.click(...from);
    assert.equal(await marked(), "", `${name}: a press unmarks it`);
  }

  // The pages inside a card go first, and pass the pull on only at their end.
  const strip = weather.locator("[data-view-strip]");
  const turned = () => strip.evaluate((element) => element.scrollLeft / element.clientWidth);
  const turns = async (goal) => {
    const until = Date.now() + scaled(5000);
    while (Math.abs((await turned()) - goal) > 0.01 && Date.now() < until) await page.waitForTimeout(20);
    assert.ok(Math.abs((await turned()) - goal) <= 0.01, `${name}: its page ${goal} comes: ${await turned()}`);
  };
  const sky = await left(weather);
  if (!(touch && engine === "webkit")) {
    // A finger's strip is the browser's own: it turns after half a page, the mouse's after less.
    await strip.scrollIntoViewIfNeeded();
    const pages = await strip.boundingBox();
    from = [pages.x + pages.width * 0.75, pages.y + 12]; // the X lies over their right end
    const turn = -pages.width * (touch ? 0.7 : 0.4);
    await pull(from, [turn, 0]);
    const late = Date.now() + scaled(5000);
    while ((await turned()) < 0.1 && Date.now() < late) await page.waitForTimeout(20);
    assert.ok((await turned()) > 0.1, `${name}: the pages come along: ${await turned()}`);
    await stands(weather, sky, 0, "the card stays while its pages turn");
    await rests();
    await turns(1);
    await pull(from, [turn, 0]);
    await rests();
    await turns(2);
    // Back over a whole page and on, in one gesture: it stays the strip's.
    from = await words(weather, "Calm in the morning");
    await pull(from, [40, 0], [-140, 0]);
    await stands(weather, sky, 0, "a pull that began in the pages stays there");
    await rests();
    await turns(2);
    await page.waitForTimeout(300);
  }
  from = await words(weather, touch && engine === "webkit" ? "A light wind from the west" : "Calm in the morning");
  const beyond = touch && engine === "webkit" ? 50 : -50;
  await pull(from, [beyond, 0]);
  await stands(weather, sky, beyond, "at their end the card comes along");
  await shot("strip-at-its-end");
  await rests();
  await stands(weather, sky, 0, "and springs back");
  // Who turns pages or reads a table flicks until nothing moves: one flick too many throws nothing away.
  await down(...from);
  for (const share of [0.1, 0.2, 0.28]) await to(from[0] + Math.sign(beyond) * wide * share, from[1]);
  await up();
  await page.waitForTimeout(500);
  await stands(weather, sky, 0, "one flick too many leaves the card in its place");
  assert.deepEqual(await asked(), [], `${name}: turning pages hides nothing`);

  // A question waits for a yes or a no: it comes along with a finger and springs back from anywhere. The mouse marks it.
  const question = page.getByRole("main").getByRole("region", { name: "Pip asks for more access" });
  await question.scrollIntoViewIfNeeded();
  const box = await question.boundingBox();
  if (touch) {
    await pull([box.x + box.width * 0.6, box.y + 14], [-box.width * 0.55, 0]);
    await stands(question, box.x, -box.width * 0.55, "a question comes along");
    await shot("question-pulled");
    await rests();
  } else {
    const line = await question.getByText("Pip asks for more access").first().boundingBox();
    await pull([line.x + 2, line.y + line.height / 2], [Math.min(line.width, 120), 0]);
    await stands(question, box.x, 0, "a question leaves the mouse to its words");
    assert.match(await marked(), /^Pip asks/, `${name}: the mouse marks a question's words`);
    await shot("question-marked");
    await rests();
    await page.mouse.click(line.x + 2, line.y + line.height / 2);
  }
  await stands(question, box.x, 0, "a question springs back");
  assert.deepEqual(await asked(), [], `${name}: a throw is no answer`);

  // A notice goes the same way, with the same line.
  const backup = page
    .locator("li")
    .filter({ has: page.getByRole("button", { name: "Dismiss The backup did not run" }) });
  from = await words(backup, "The disk was not there");
  await pull(from, [(await backup.boundingBox()).width * 0.5, 0]);
  await rests();
  await backup.waitFor({ state: "detached" });
  await undo.click();
  await backup.waitFor();

  // The left menu: the drawer closes on a phone, the column folds and opens on a desk.
  if (phone) {
    const drawer = page.locator("dialog.mobile-navigation");
    await page.getByRole("button", { name: "Open navigation", exact: true }).click();
    const list = await drawer.locator("nav").boundingBox();
    await pull([list.x + list.width * 0.8, list.y + 60], [-150, 0]);
    await stands(drawer, 0, -150, "the menu comes along");
    await shot("menu-pulled");
    await rests();
    await page.waitForFunction(() => !document.querySelector("dialog.mobile-navigation").open);
  } else {
    const column = page.locator("aside[data-pulls]").first();
    const size = async () => (await column.boundingBox()).width;
    const settles = async (goal, why) => {
      const until = Date.now() + scaled(5000);
      while (Math.abs((await size()) - goal) > 1.5 && Date.now() < until) await page.waitForTimeout(20);
      assert.ok(Math.abs((await size()) - goal) <= 1.5, `${name}: ${why}: ${await size()}, not ${goal}`);
    };
    const whole = await size();
    await pull([whole - 60, 450], [-40, 0]);
    await settles(whole - 40, "the column comes along");
    await rests();
    await settles(whole, "and springs back");
    await pull([whole - 60, 450], [-120, 0]);
    await settles(whole - 120, "the column comes along further");
    await shot("column-pulled");
    await rests();
    await settles(56, "it folds to its icons");
    await pull([28, 450], [130, 0]);
    await rests();
    await settles(whole, "it opens again");
    if (!(touch && engine === "webkit")) await turns(2); // the card beside it is on its page again
  }

  // The chat's top row: beside the page it goes away to the right, below it the panel goes down and comes up.
  const row = page.locator(".chat-panel-header").first();
  if (phone) {
    await page.getByRole("tab", { name: "Chat" }).scrollIntoViewIfNeeded();
    const read = await scroller.evaluate((element) => element.scrollTop);
    await page.getByRole("tab", { name: "Chat" }).click();
    const place = () =>
      page.evaluate(() => {
        const [panel, scroll] = [".workspace-panel", ".workspace-scroll"].map((name) => document.querySelector(name));
        return Math.round(panel.getBoundingClientRect().top - scroll.getBoundingClientRect().top);
      });
    // Until the glide has ended too: just before its end is told, WebKit gives an old place for a moment.
    const glides = () => page.evaluate(() => document.querySelector(".workspace-panel").style.transition !== "");
    const comes = async (goal, why) => {
      const until = Date.now() + scaled(5000);
      while ((Math.abs((await place()) - goal) > 2 || (await glides())) && Date.now() < until)
        await page.waitForTimeout(20);
      const stands = await page.evaluate(() => {
        const { style, dataset } = document.querySelector(".workspace-panel");
        return JSON.stringify({ style: style.cssText, ...dataset });
      });
      assert.ok(Math.abs((await place()) - goal) <= 2, `${name}: ${why}: ${await place()}, not ${goal} ${stands}`);
      assert.equal(await glides(), false, `${name}: ${why}: the glide ends ${stands}`);
      await page.waitForTimeout(200);
    };
    const room = await scroller.evaluate((element) => element.clientHeight);
    await comes(0, "the chat's tab opens it");
    const grip = async () => {
      const at = await row.boundingBox();
      return [at.x + at.width * 0.55, at.y + at.height / 2];
    };
    await pull(await grip(), [0, 120]);
    await comes(120, "the panel comes along down");
    await shot("chat-pulled");
    await rests();
    await comes(0, "a short pull springs back up");
    await pull(await grip(), [0, room * 0.45]);
    await rests();
    const chosen = (tab) => page.locator(`[role="tab"][aria-selected="true"]`, { hasText: tab }).waitFor();
    await chosen("Page");
    assert.equal(await scroller.evaluate((element) => element.scrollTop), read, `${name}: a long one leaves the page`);
    // At the end of the page only the row of tabs stands: it brings the chat up from there.
    await scroller.evaluate((element) => element.scrollTo({ top: element.scrollHeight, behavior: "instant" }));
    const rows = await page.locator(".workspace-tabs").boundingBox();
    const end = await place();
    const tab = [rows.x + rows.width * 0.7, rows.y + rows.height / 2];
    await pull(tab, [0, -100]);
    await comes(end - 100, "the chat comes along up");
    await shot("chat-coming");
    await rests();
    await comes(end, "a short pull springs back down");
    await chosen("Page");
    // One jump: a quick mouse is beside the thin row with its first move.
    await down(...tab);
    await to(tab[0], tab[1] - room * 0.4);
    await rests();
    await comes(0, "a pull up opens it");
    await backToPage(page).waitFor();
  } else {
    const chat = page.locator(".workspace-panel aside").first();
    const at = await row.boundingBox();
    const start = await left(chat);
    const grip = [at.x + at.width * 0.55, at.y + at.height / 2];
    await pull(grip, [60, 0]);
    await stands(chat, start, 60, "the chat comes along");
    await rests();
    await stands(chat, start, 0, "the chat springs back");
    await pull(grip, [at.width * 0.4, 0]);
    await stands(chat, start, at.width * 0.4, "the chat comes along further");
    await shot("chat-pulled");
    await rests();
    await row.waitFor({ state: "detached" });
    await page.locator("aside[data-pulls]").first().waitFor();
  }
  result.walked.push(name);
  await context.close();
}

async function walks([engine, type]) {
  const browser = await type.launch();
  try {
    for (const width of [390, 1280]) for (const touch of [true, false]) await walk(browser, engine, width, touch);
    await walk(browser, engine, 1280, false, true);
  } catch (error) {
    const page = browser.contexts().at(-1)?.pages()[0];
    if (pictures) await page?.screenshot({ path: `${pictures}/failed-${engine}.png` });
    throw error;
  } finally {
    await browser.close();
  }
}

// One browser after the other: side by side, a page once did not load in its time on a machine with four processors;
// the crowd there is a guess. One that fails does not keep the other from its walk.
const engines = Object.entries({ chromium, webkit }).filter(([engine]) => !only || only.startsWith(engine));
const ends = [];
try {
  await warmJourney(server, `${root}/e2e/cards-follow.html`);
  for (const each of engines) ends.push(...(await Promise.allSettled([walks(each)])));
} finally {
  await server.close();
}
const failed = ends.flatMap((end) => (end.status === "rejected" ? [end.reason] : []));
if (failed.length) throw new AggregateError(failed);
console.log(JSON.stringify(result));
