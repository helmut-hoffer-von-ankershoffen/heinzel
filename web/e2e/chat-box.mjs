// The message box of a chat: the words have its whole width, and the plus, the gauge, the model and the round buttons
// stand in one row under them. Measured in Chromium and WebKit at five widths, in light, dark and both sides of Paper:
// at rest, with a picked connector, and while an answer runs (two round buttons), these two on a model with a long name.
// The box grows by a line of text at a time and by nothing else, and a press beside the text puts the cursor into it.
// Usage: node e2e/chat-box.mjs THEME_LIST_JSON [SCREENSHOT_DIR]
import assert from "node:assert/strict";
import { mkdirSync, readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { chromium, webkit } from "playwright-core";
import { scaled } from "./timing.mjs";
import { journeyServer } from "./vite-server.mjs";

const [themeFile, shots] = process.argv.slice(2);
assert.ok(themeFile, "usage: chat-box.mjs THEME_LIST_JSON [SCREENSHOT_DIR]");
const themeList = JSON.parse(readFileSync(themeFile, "utf8"));
const axe = readFileSync(createRequire(import.meta.url).resolve("axe-core/axe.min.js"), "utf8");
if (shots) mkdirSync(shots, { recursive: true });

const WIDTHS = [320, 375, 420, 768, 1280];
const LOOKS = [
  ["default", "light"],
  ["default", "dark"],
  ["paper", "light"],
  ["paper", "dark"],
];
const STATES = ["rest", "connector", "running"];
const LINE = 22; // px: one line of the text in it
const SENTENCE = "Schreib der Hausverwaltung bitte wegen der Heizung im Keller."; // 61 characters
const MORE = ` ${SENTENCE} Seit Dienstag bleibt alles kalt, und am Freitag kommt niemand nach Hause: Bitte einen anderen Termin nennen.`;
const helmi = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAV";
const at = new Date().toISOString();
const said = (seq, role, text, more) => ({
  ...{ id: `m${seq}`, seq, role, text, at, status: "completed", turn_id: `t${seq}` },
  ...more,
});

const TITLES = { "claude-sonnet-5-6": "Sonnet 5.6", "claude-fable-5-2": "Fable 5.2 with a very long name of its own" };
/** What the next answer runs on, and what else there is, as hz says it. */
function chatModel(model) {
  const next = { model, title: TITLES[model], effort: "medium", effort_title: "Medium" };
  const models = Object.entries(TITLES).map(([model, title]) => ({
    ...{ model, title, line: "Good at nearly everything.", usable: true, why_not: "", usual_effort: "medium" },
    efforts: [{ effort: "medium", title: "Medium" }],
  }));
  return {
    ...{ session_id: helmi, provider: "anthropic", company: "Anthropic", problem: null, limit: null },
    ...{ chosen: { model, effort: "medium", by: "person" }, next, usual: next, models },
  };
}

/** What hz answers. An answer that is asked for never comes: it runs as long as the page is open. */
function answers() {
  let chosen = "claude-sonnet-5-6";
  const messages = [said(1, "user", "Good morning."), said(2, "assistant", "Good morning. It is dry today.")];
  const costs = { spent_usd: 0, session_max_usd: 2, message_max_usd: 0.2, unknown_turns: 0 };
  const session = {
    ...{ session_id: helmi, heinzel_id: helmi, name: "Helmi", state: "awake", has_more: false, costs },
    ...{
      messages,
      queue_head: null,
      pending_actions: [],
      questions: [],
      contracts: [],
      attachments: [],
      schedule: null,
    },
  };
  const pubmed = {
    ...{ place: "known:pubmed", name: "PubMed", about: "Finds papers.", letter: "P", state: "ready", why: "" },
    ...{ account: "", since: null, signing_in: null, by_itself: "no", yes_as: null, last_used: null, last_fault: null },
    ...{ source: "known", picture: null, tools: 4, off_here: false },
  };
  const talk = { kind: "talk", tokens: 40_000, count: 2, items: [] };
  return {
    "heinzel/session": session,
    "heinzel/sessions": { sessions: [{ ...session, last_seq: 3, updated_at: at, activity: "idle" }] },
    "heinzel/chat": ({ request_id, message }) => {
      messages.push({ ...said(3, "user", message), id: request_id, status: "pending" });
      return { session_id: helmi, request_id, disposition: "queued", inbox_position: 3 };
    },
    "stream/heinzel/answer-chat": () => new Promise(() => {}),
    "heinzel/notification-proposals": { items: [], has_more: false },
    "heinzel/latest-scheduled-agent-proposal": null,
    "heinzel/latest-profile-proposal": null,
    "heinzel/connected-read-set-proposal": null,
    "heinzel/chat-context": {
      ...{
        session_id: helmi,
        model: "claude-sonnet-5-6",
        limit: 200_000,
        used: 40_000,
        measured: true,
        counted: 40_000,
      },
      ...{ counted_at: at, answering: false, parts: [talk], talk: 8200, talk_room: 13_700 },
      ...{ questions_left: 26, sums_up_at: null },
    },
    "heinzel/chat-model": () => chatModel(chosen),
    "heinzel/set-chat-model": ({ model }) => {
      chosen = model;
      return chatModel(chosen);
    },
    "heinzel/adding": {
      ...{ pictures: true, pictures_why: "", folders: true, folders_why: "", most_bytes: 20_000_000, most_files: 10 },
      ...{ accept: ["image/*"], endings: [".png"], goes_to: "Claude", machine: "Mac mini" },
    },
    "heinzel/tool-places": { places: [pubmed], hidden: [], machine: "Mac mini", here: true },
    "system/theme/signals": { daypart: "day", weather: null, refresh: 3600 },
  };
}

/** The box as it is drawn now: how much of it the text has, and what else stands where. */
const measured = (page) =>
  page.evaluate(() => {
    const box = document.querySelector("[data-chat-field]");
    const field = box.querySelector("textarea");
    const [outer, text] = [box, field].map((part) => part.getBoundingClientRect());
    // All but the one that takes out a connector, above the text.
    const buttons = [...box.querySelectorAll("button")].filter(
      (button) => button.getBoundingClientRect().bottom > text.top + 20,
    );
    const places = buttons.map((button) => button.getBoundingClientRect());
    return {
      share: text.width / outer.width,
      height: Math.round(outer.height * 10) / 10,
      under: places.every((place) => place.top >= text.bottom - 0.5),
      row: places.every((place) => Math.abs(place.top + place.height / 2 - places[0].top - places[0].height / 2) < 1),
      inside: places.every((place) => place.left >= outer.left && place.right <= outer.right + 0.5),
      apart: places.every((place, index) => index === 0 || place.left >= places[index - 1].right - 0.5),
      finger: places.every((place) => place.height >= 41.5 && place.width >= 43.5),
      names: buttons.map((button) => button.ariaLabel),
      /** Between the plus and the next button. */
      gap: [(places[0].right + places[1].left) / 2, places[0].top + places[0].height / 2],
      ends: [places[0].left - outer.left, outer.right - places.at(-1).right].map(Math.round),
    };
  });

/** What Tab meets from the text on, up to the last button of the box. */
async function byTab(page, field, count) {
  await field.focus();
  const met = [];
  for (let press = 0; press < count; press += 1) {
    await page.keyboard.press("Tab");
    met.push(await page.evaluate(() => document.activeElement.ariaLabel));
  }
  return met;
}

async function walk(browser, base, engine, [theme, mode]) {
  const context = await browser.newContext({ viewport: { width: 1280, height: 800 }, colorScheme: mode });
  const page = await context.newPage();
  const errors = [];
  page.on("pageerror", (error) => errors.push(String(error)));
  const known = { ...answers(), "system/theme/list": { ...themeList, selected: theme } };
  await page.route(
    (url) => url.pathname.startsWith("/api/"),
    async (route) => {
      const path = new URL(route.request().url()).pathname.slice(5);
      const answer = known[path];
      if (typeof answer === "function") await route.fulfill({ json: await answer(route.request().postDataJSON()) });
      else if (answer !== undefined) await route.fulfill({ json: answer });
      else await route.fulfill({ status: 404, json: { error: `no answer for ${path}` } });
    },
  );
  await page.goto(`${base}/e2e/chat-add.html?mode=${mode}&heinzel=${helmi}`);
  const field = page.getByRole("textbox", { name: "Message Helmi" });
  await field.waitFor({ timeout: scaled(60_000) });
  await page.waitForFunction(() => document.querySelector("textarea")?.disabled === false);
  await page.locator("[data-chat-model]").waitFor();
  await page.locator("[data-chat-field] [data-room-says]").waitFor({ state: "attached" });
  if (theme === "paper") await page.waitForFunction(() => document.documentElement.hasAttribute("data-paper-theme"));
  await page.evaluate(() => document.fonts.ready);
  const plus = page.getByRole("button", { name: "Add files, photos or connectors" });
  for (const state of STATES) {
    await page.setViewportSize({ width: 1280, height: 800 });
    if (state === "connector") {
      await page.locator("[data-chat-model]").click();
      await page.getByRole("radio", { name: /^Fable 5\.2/ }).click();
      await page.getByRole("button", { name: /^Fable 5\.2 with a very long name/ }).waitFor();
      await page.keyboard.press("Escape");
      await page.getByRole("radio").first().waitFor({ state: "detached" });
      await plus.click();
      await page.getByRole("menuitem", { name: /Connectors/ }).click();
      await page.locator("[data-place-pick]").click();
      await page.getByText("with PubMed").waitFor();
    }
    if (state === "running") {
      await page.getByRole("button", { name: "Leave out PubMed" }).click();
      await field.fill("And tomorrow?");
      await field.press("Enter");
      await page.getByRole("button", { name: "Stop", exact: true }).waitFor();
    }
    await box(page, field, plus, [engine, theme, mode, state]);
  }
  assert.deepEqual(errors, [], `${engine} ${theme} ${mode}`);
  await context.close();
}

/** The box in one state, at every width. */
async function box(page, field, plus, [engine, theme, mode, state]) {
  const what = `${engine} ${theme} ${mode} ${state}`;
  const buttons = state === "running" ? 5 : 4;
  const picture = async (width, name) => {
    if (shots) await page.screenshot({ path: `${shots}/${engine}-${theme}-${mode}-${state}-${width}${name}.png` });
  };
  for (const width of WIDTHS) {
    const where = `${what} at ${width}`;
    await page.setViewportSize({ width, height: 800 });
    await field.fill("");
    await page.waitForTimeout(100); // its height follows a new width in the next frame
    const empty = await measured(page);
    if (state !== "connector") assert.ok(empty.height <= 84, `${where}: the empty box is low: ${empty.height}`);
    await picture(width, "-empty");

    await field.fill(SENTENCE);
    const { share, height, names, ends, gap: _, ...sound } = await measured(page);
    assert.ok(share >= 0.85, `${where}: the text has ${Math.round(share * 100)} % of the box`);
    assert.deepEqual(sound, { under: true, row: true, inside: true, apart: true, finger: true }, `${where}: ${names}`);
    assert.equal(names.length, buttons, `${where}: ${names}`);
    assert.ok(Math.max(...ends) <= 2, `${where}: the plus at the left edge, the round button at the right: ${ends}`);
    assert.equal((height - empty.height) % LINE, 0, `${where}: it grew by whole lines: ${empty.height} to ${height}`);
    await picture(width, "");

    // Word by word: it gains the height of one line when one begins, and nothing else ever moves it. A dark page has
    // the same measures as a light one.
    if (mode === "dark") continue;
    let before = empty.height;
    let text = "";
    for (const word of `${SENTENCE}${MORE}`.split(" ")) {
      text += `${word} `;
      await field.fill(text);
      const now = (await measured(page)).height;
      const gained = Math.round((now - before) * 10) / 10;
      assert.ok(gained === 0 || gained === LINE, `${where}: ${gained} px with "${word}"`);
      before = now;
    }
    assert.ok(before > empty.height, `${where}: the long text has more than one line`);
  }

  // A press beside the text, in the row under it: the cursor goes to the end of what is written; one who writes in the
  // middle stays there, and a button keeps its own press.
  await field.fill(SENTENCE);
  await plus.focus();
  const { gap } = await measured(page);
  const cursor = () =>
    field.evaluate((node) => (document.activeElement === node ? [node.selectionStart, node.selectionEnd] : null));
  assert.equal(await cursor(), null);
  await page.mouse.click(...gap);
  assert.deepEqual(await cursor(), [SENTENCE.length, SENTENCE.length], `${what}: a press beside the text`);
  await field.evaluate((node) => node.setSelectionRange(7, 7));
  await page.evaluate(() => {
    window.left = 0;
    document.querySelector("textarea").addEventListener("blur", () => (window.left += 1));
  });
  await page.mouse.click(...gap);
  assert.deepEqual(await cursor(), [7, 7], `${what}: whoever writes stays where they are`);
  assert.equal(await page.evaluate(() => window.left), 0, `${what}: a phone's keyboard would not go and come`);

  const { names } = await measured(page);
  // WebKit's Tab leaves out buttons, as Safari does on a Mac unless somebody asked for them.
  if (engine === "chromium")
    assert.deepEqual(
      await byTab(page, field, buttons),
      names,
      `${what}: the text first, then its buttons from the left`,
    );
  assert.equal(names[0], "Add files, photos or connectors");
  assert.equal(names.at(-1), "Send");

  // Where hardly any height is left all stands in one row, but not where that would squeeze the words. A chat of 567 px
  // is what the smallest iPhone has in landscape, between the bars at its sides.
  await field.fill(SENTENCE);
  await page.evaluate(() => document.documentElement.setAttribute("data-low-writing", "true"));
  for (const [width, one] of [
    [567, true],
    [320, false],
  ]) {
    await page.setViewportSize({ width, height: 300 });
    const { share, under } = await measured(page);
    assert.equal(under, !one, `${what}: ${one ? "one row" : "two rows"} at ${width} px with a keyboard`);
    if (!one) assert.ok(share >= 0.85, `${what}: ${share} at ${width} px with a keyboard`);
  }
  await page.evaluate(() => document.documentElement.removeAttribute("data-low-writing"));

  await page.evaluate(axe);
  const violations = await page.evaluate(async () => {
    const tags = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"];
    const found = await window.axe.run("[data-chat-field]", { runOnly: { type: "tag", values: tags } });
    return found.violations.map((one) => `${one.id}: ${one.nodes.map((node) => node.target.join(" ")).join("; ")}`);
  });
  assert.deepEqual(violations, [], `axe on ${what}`);
}

const server = await journeyServer("chat-add", { configFile: "vite.config.ts" });
await server.listen();
const base = `http://127.0.0.1:${server.httpServer.address().port}`;
const done = [];
const faults = []; // every one is told, so that one run shows them all
try {
  for (const [engine, type] of Object.entries({ chromium, webkit })) {
    const browser = await type.launch({ headless: true });
    try {
      for (const look of LOOKS)
        await walk(browser, base, engine, look).catch((error) => faults.push(error.stack ?? String(error)));
      done.push(engine);
    } finally {
      await browser.close();
    }
  }
} finally {
  await server.close();
}
console.log(JSON.stringify(done));
assert.deepEqual(faults, []);
