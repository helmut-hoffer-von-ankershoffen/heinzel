// A long chat turn against a real isolated `hz ui` with a scripted model (tests/e2e/web_long_turn_test.py): thirty steps
// finish, a Stop ends another turn within two seconds and keeps what is there, and the next message works at once.
// argv: the app's URL and the browser; each runs at a desktop's and a phone's width. HZ_LONG_TURN_PICTURES: a folder for pictures of the running turn.
import assert from "node:assert/strict";
import { readFileSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";
import { chromium, webkit } from "playwright-core";
import {
  heinzelComposer,
  openAppWithSetupClosed,
  openInside,
  openOrCreateHeinzel,
  reportJourneyFailure,
} from "./chat-ready.mjs";
import { scaled } from "./timing.mjs";

const require = createRequire(import.meta.url);
const [address, engine] = process.argv.slice(2);
const url = new URL(address);
const token = /(?:^#|&)token=([^&]+)/.exec(url.hash)?.[1] ?? "";
url.pathname = "/doctor";
const step = Number(process.env.HZ_LONG_TURN_STEP ?? "0.05") * 1000;
const pictures = process.env.HZ_LONG_TURN_PICTURES;
/** Lets the scripted turn go on: it waits at two places until this browser has looked. */
const looked = (gate) => writeFileSync(`${process.env.HZ_LONG_TURN_GATES}/${gate}`, "");
const axe = readFileSync(require.resolve("axe-core/axe.min.js"), "utf8");

async function accessible(page, selector) {
  await page.evaluate(axe);
  const violations = await page.evaluate(async (selector) => {
    const found = await window.axe.run(document.querySelector(selector), {
      runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"] },
    });
    return found.violations.map((item) => `${item.id}: ${item.nodes.map((n) => n.target.join(" ")).join("; ")}`);
  }, selector);
  assert.deepEqual(violations, [], `axe in ${selector}`);
}

/** The page above the phone's chat grows in the very moment of the next press, as the Doctor's live figures can. */
const growsWithThePress = (page) =>
  page.evaluate(() => {
    const rule = document.createElement("style");
    rule.textContent = ":root[data-test-grown] main#content::after { content: ''; display: block; height: 12.25px }";
    document.head.append(rule);
    const grow = () => document.documentElement.setAttribute("data-test-grown", "");
    window.addEventListener("pointerdown", grow, { capture: true, once: true });
  });

/** Watches every frame of the running answer: what the line says, whether it jumps, and what stands beside it. */
const watch = (page) =>
  page.evaluate(() => {
    const seen = { heights: [], hidden: [], twice: [], cut: false, offered: false, texts: [] };
    window.lineSeen = seen;
    const look = () => {
      const line = document.querySelector("[data-working-line]");
      if (line) {
        const [doing, elapsed] = [line.querySelector("[data-doing]"), line.querySelector("[data-elapsed]")];
        const row = (line.querySelector("summary") ?? doing.parentElement.parentElement).getBoundingClientRect();
        if (!seen.heights.includes(Math.round(row.height))) seen.heights.push(Math.round(row.height));
        const time = elapsed.getBoundingClientRect();
        const text = `${doing.textContent}${elapsed.textContent}`;
        if (time.width === 0 || time.right > row.right + 0.5 || time.right > innerWidth) seen.hidden.push(text);
        if (doing.scrollWidth > doing.clientWidth) seen.cut = true;
        if (document.querySelector('[data-message-state="sending"], [data-message-state="answering"]'))
          seen.twice.push(text);
        if (/Propose check-in/.test(document.body.textContent ?? "")) seen.offered = true;
        if (seen.texts.at(-1) !== text) seen.texts.push(text);
      }
      requestAnimationFrame(look);
    };
    look();
  });

/** The contrast of a control's words against what is really behind them, whatever way its colours are written. */
const contrast = (control) =>
  control.evaluate((node) => {
    const canvas = document.createElement("canvas").getContext("2d", { willReadFrequently: true });
    const behind = [];
    for (let at = node; at; at = at.parentElement) behind.unshift(getComputedStyle(at).backgroundColor);
    canvas.fillStyle = "white";
    canvas.fillRect(0, 0, 1, 1);
    const luminance = () => {
      const [r, g, b] = [...canvas.getImageData(0, 0, 1, 1).data].map((value) => {
        const part = value / 255;
        return part <= 0.04045 ? part / 12.92 : ((part + 0.055) / 1.055) ** 2.4;
      });
      return 0.2126 * r + 0.7152 * g + 0.0722 * b;
    };
    const paint = (colour) => {
      canvas.fillStyle = colour;
      canvas.fillRect(0, 0, 1, 1);
      return luminance();
    };
    const back = behind.map(paint).at(-1);
    canvas.globalAlpha = Number(getComputedStyle(node).opacity);
    const front = paint(getComputedStyle(node).color);
    return (Math.max(back, front) + 0.05) / (Math.min(back, front) + 0.05);
  });

/** The whole journey at one width; the second one finds the Heinzel the first one made. */
async function journey(page, width) {
  const phone = width < 700;
  const picture = (name) =>
    pictures ? page.screenshot({ path: `${pictures}/${name}-${engine}-${width}.png` }) : Promise.resolve();
  const chat = page.getByRole("complementary", { name: "Chat" });
  const composer = heinzelComposer(page);
  const send = chat.getByRole("button", { name: "Send", exact: true });
  const stop = chat.getByRole("button", { name: "Stop", exact: true });
  const shown = (text) => chat.locator('[data-message-speaker="heinzel"]').filter({ hasText: text }).last();

  await openAppWithSetupClosed(page, url);
  await openOrCreateHeinzel(page, "Read my thirty letters.");

  // Thirty steps, far more than the old limit of twelve, and the answer.
  await watch(page);
  await send.click({ trial: true }); // in sight and at rest: the phone's panel slides in
  const place = await send.boundingBox();
  const asked = Date.now();
  await growsWithThePress(page);
  // Pressed at its place, as a person does. `send.click()` counts a quarter of a pixel, all that a grown page leaves
  // over, as "not stable" and scrolls the page itself before it tries again.
  await page.mouse.click(place.x + place.width / 2, place.y + place.height / 2);
  await stop.waitFor();
  assert.equal(await send.count(), 0, "Stop stands in the place of Send");
  const { y, ...rest } = await stop.boundingBox();
  assert.deepEqual({ ...rest, y: place.y }, place, "Stop is as large as Send");
  // A page is scrolled by whole pixels, so a part of one may be left over.
  assert.ok(Math.abs(y - place.y) < 1, `nothing jumps when Send becomes Stop: ${place.y} became ${y}`);
  await page.waitForTimeout(step * 8);
  await picture("running");
  // The Heinzelmännchen at its work moves, and stands still for whoever wants no motion.
  const moving = () =>
    page.evaluate(() => document.querySelector("[data-picture]")?.getAnimations({ subtree: true }).length ?? -1);
  assert.ok((await moving()) > 0, "the picture beside the words moves");
  const beside = await page.evaluate(() => {
    const figure = document.querySelector("[data-picture]").getBoundingClientRect();
    const words = document.querySelector("[data-working-line] [data-doing]").getBoundingClientRect();
    return words.top < figure.bottom && words.bottom > figure.top && words.left >= figure.right - 1;
  });
  assert.ok(beside, "the figure stands beside its words, not above them");
  await page.emulateMedia({ reducedMotion: "reduce" });
  assert.equal(await moving(), 0, "without motion the picture is still, and there");
  await page.emulateMedia({ reducedMotion: null });
  for (const colorScheme of ["dark", "light"]) {
    await page.emulateMedia({ colorScheme });
    await page.waitForFunction(
      (dark) => document.documentElement.classList.contains("dark") === dark,
      colorScheme === "dark",
    );
    await stop.evaluate((node) => Promise.all(node.getAnimations().map((animation) => animation.finished)));
    const ratio = await contrast(stop);
    assert.ok(ratio >= 4.5, `Stop has a contrast of ${ratio.toFixed(1)} in ${colorScheme}`);
    if (colorScheme === "dark") await picture("running-dark");
  }
  await accessible(page, '[aria-label="Chat"] form');
  await chat
    .locator("[data-doing]")
    .getByText("Look up which of the letters")
    .waitFor({ timeout: scaled(60_000) + step * 40 });
  await picture("long-title");
  looked("long-title");
  await shown("All thirty letters are read.").waitFor({ timeout: scaled(60_000) });
  await send.waitFor();
  const seconds = Math.round((Date.now() - asked) / 1000);
  const seen = await page.evaluate(() => window.lineSeen);
  assert.deepEqual(seen.heights.length, 1, `the line kept its height: ${seen.heights}`);
  assert.deepEqual(seen.hidden, [], "the time is always in sight");
  assert.deepEqual(seen.twice, [], "one state at a time");
  assert.equal(seen.offered, false, "no check-in is offered while it works");
  assert.equal(seen.cut, true, "a long title gives way, not the time");
  assert.ok(
    seen.texts.some((text) => /^Read a letter · step \d+ · \d+:\d\d$/.test(text)),
    seen.texts.join("\n"),
  );
  // One quiet line stands below the answer: its steps are behind it. The rest is in the chat's side panel.
  const last = chat.getByText("About this answer", { exact: true }).last();
  await last.waitFor();
  const end = chat.locator("[data-newest]");
  await end.evaluate((node) => node.parentElement.scrollTo({ top: node.parentElement.scrollHeight }));
  assert.equal(await end.evaluate((node) => node.nextElementSibling?.textContent ?? ""), "");
  await picture("end");
  await chat.getByRole("button", { name: "Look inside", exact: true }).click();
  await chat.getByRole("complementary", { name: /^Inside / }).waitFor();
  await picture("menu");
  await chat.getByRole("button", { name: "Look inside", exact: true }).click();
  await openInside(page, "Everything it did here");
  const log = chat.getByRole("region", { name: "What the tools did" });
  await log.getByText(/^For “All thirty letters are read\. Two of them wait…” · 20 events$/).waitFor();
  await picture("log");
  await page.keyboard.press("Escape");
  await openInside(page, "Check in every five minutes");
  const checkIn = chat.getByRole("region", { name: "Five-minute check-in" });
  assert.ok(await checkIn.getByRole("button", { name: "Propose check-in schedule" }).isVisible());
  await picture("check-in");
  await checkIn.getByRole("button", { name: "Close the check-in" }).click();
  await checkIn.waitFor({ state: "detached" });
  // The steps stay with the answer, in plain words.
  const taken = chat.getByText("About this answer", { exact: true }).last();
  await taken.click();
  await chat
    .getByText(/^30 steps · \d+:\d\d$/)
    .last()
    .waitFor();
  const steps = chat.getByRole("region", { name: "Steps of this answer" }).getByRole("listitem");
  await steps.nth(29).waitFor();
  assert.equal(await steps.count(), 30);
  await page.waitForFunction(() => {
    const [list, box] = [
      document.querySelector('[aria-label="Steps of this answer"]'),
      document.querySelector('[aria-label="Chat"] form'),
    ];
    return list.getBoundingClientRect().bottom <= box.getBoundingClientRect().top + 1;
  });
  await picture("steps");
  await taken.click();

  // A Stop keeps the words that were written, and the next message is answered at once.
  const stops = chat.locator('[data-turn-ending="stopped"]');
  const stopped = await stops.count();
  await composer.fill("Write me a poem.");
  await send.click();
  await chat
    .locator("[data-streaming]")
    .getByText("The gate stands open")
    .waitFor({ timeout: scaled(20_000) });
  await stop.waitFor();
  const pressed = Date.now();
  await (phone ? stop.tap() : page.keyboard.press("Escape"));
  await stops.nth(stopped).waitFor({ timeout: scaled(5000) });
  const took = Date.now() - pressed;
  assert.ok(took < scaled(2000), `the Stop showed after ${took} ms`);
  assert.ok(await shown("The gate stands open").isVisible(), "what was written stays");
  await picture("stopped");
  await accessible(page, '[aria-label="Chat"] form');
  await composer.fill("Are you there?");
  await send.click();
  await shown("I am here.").waitFor({ timeout: scaled(20_000) });
  assert.equal(await chat.getByText("Not answered").count(), 0, "nothing had to be set aside");
  return { stopMs: took, seconds, heldAt: page.url() };
}

/** The page is closed while hz works: another one finds the line, and a third one the answer nobody waited for. */
async function closedPage(page) {
  const chat = (at) => at.getByRole("complementary", { name: "Chat" });
  await heinzelComposer(page).fill("Read my letters again while I am away.");
  await chat(page).getByRole("button", { name: "Send", exact: true }).click();
  await chat(page)
    .locator("[data-elapsed]")
    .getByText("step 5") // where the scripted turn waits
    .waitFor({ timeout: scaled(20_000) + step * 10 });
  const context = page.context();
  const session = new URL(page.url());
  await page.close();
  const second = await context.newPage();
  await second.goto(session.href);
  const elapsed = chat(second).locator("[data-elapsed]");
  await elapsed.getByText("step 5").waitFor({ timeout: scaled(20_000) });
  assert.match(await elapsed.textContent(), /^ · step \d+ · \d+:\d\d$/);
  assert.equal(await chat(second).getByRole("button", { name: "Stop", exact: true }).count(), 1);
  if (pictures) await second.screenshot({ path: `${pictures}/reopened-${engine}-1440.png` });
  await second.close();
  looked("away");
  // Nobody looks at the chat now; hz alone says when it is done.
  const asked = new URL("/api/heinzel/session", session);
  asked.searchParams.set("session_id", session.searchParams.get("chat"));
  const deadline = Date.now() + scaled(20_000) + step * 40;
  while ((await (await fetch(asked, { headers: { Authorization: `Bearer ${token}` } })).json()).queue_head) {
    assert.ok(Date.now() < deadline, "the turn went on without a page");
    await new Promise((done) => setTimeout(done, 200));
  }
  const third = await context.newPage();
  await third.goto(session.href);
  await chat(third)
    .getByText("The letters are read again.")
    .waitFor({ timeout: scaled(20_000) });
  assert.equal(await chat(third).getByText("Not answered").count(), 0);
  return third;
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
    if (!phone && engine === "chromium") page = await closedPage(page); // hz's doing, not the engine's
    assert.deepEqual(errors, []);
    await context.close();
  }
  process.stdout.write(`${JSON.stringify({ longTurn: "verified", found })}\n`);
} catch (error) {
  await reportJourneyFailure(page, token, error);
} finally {
  await browser.close();
}
