// A second card comes, or moves up, under a finger that is about to press or has just pressed: no press on that place
// goes to a card its person has not read. The real chat with made-up answers on a phone, with taps, in Chromium and
// WebKit. And a card that has just come is pressed with a real mouse: its press counts, or its button shows that it
// takes none yet. Usage: node e2e/cards-second.mjs chromium|webkit [unsteady] (without the app's guard, to see what it
// holds); HZ_CARDS_PICTURES: a folder for pictures of the button that rests, on a phone and a desk.
import assert from "node:assert/strict";
import { chromium, webkit } from "playwright-core";
import { journeyServer } from "./vite-server.mjs";

const [engine = "chromium", unsteady] = process.argv.slice(2);
const pip = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAV";
const at = new Date().toISOString();
const card = (id, title) => ({
  id,
  tool: "mcp__home-calendar__create_event",
  module: "mcp:home-calendar",
  operation: "create_event",
  command: `mcp:home-calendar.create_event title=${id}`,
  does: "use “create_event” of the connected server “home-calendar”",
  more: "",
  values: [{ name: "Title", value: title, own: false, guessed: false }],
  arguments: { title },
  status: "pending",
  proposed: at,
  mcp_authorized: false,
});
const DENTIST = card("a1", "Dentist, Emil");
const SWIMMING = card("a2", "Swimming, Emil");

/** What hz holds: the cards, and which of them were approved. */
function hz() {
  const now = { actions: [DENTIST], approved: [] };
  const chat = () => ({
    id: "c1",
    personal_session_id: pip,
    context: { kind: "heinzel" },
    costs: {},
    title: "Pip",
    created: at,
    updated: at,
    actions: now.actions,
  });
  const answers = {
    "/api/heinzel/session": () => ({
      session_id: pip,
      heinzel_id: pip,
      name: "Pip",
      state: "awake",
      last_seq: 2,
      messages: [
        { id: "m1", seq: 1, role: "user", text: "Emil has two dates", status: "completed", at },
        { id: "m2", seq: 2, role: "assistant", text: "For you to look at.", status: "completed", at },
      ],
    }),
    "/api/heinzel/sessions": () => ({ sessions: [] }),
    "/api/heinzel/data-rights": () => ({ session_id: pip, ai: "Claude Code", allowed: [], questions: [], missed: [] }),
    "/api/heinzel/web-searches": () => ({ session_id: pip, question: null, turns: [] }),
    "/api/system/runner/chat/heinzel-actions": () => [chat()],
    "/api/system/runner/chat/confirm": (query) => {
      now.approved.push(query.get("action"));
      now.actions = now.actions.map((one) => (one.id === query.get("action") ? { ...one, status: "done" } : one));
      return chat();
    },
  };
  return { now, answers };
}

const server = await journeyServer("chat-cards");
const root = server.resolvedUrls.local[0].replace(/\/$/, "");
const browser = await { chromium, webkit }[engine].launch({ headless: true });
const errors = [];
const pictures = process.env.HZ_CARDS_PICTURES;
const PHONE = { viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true };
const DESK = { viewport: { width: 1280, height: 900 } };

async function mounted(size, actions) {
  const context = await browser.newContext(size);
  const page = await context.newPage();
  page.on("pageerror", (error) => errors.push(String(error)));
  const { now, answers } = hz();
  now.actions = actions;
  await page.route(
    (url) => url.pathname.startsWith("/api/"),
    async (route) => {
      const url = new URL(route.request().url());
      const body = answers[url.pathname]?.(url.searchParams);
      if (body === undefined) await route.fulfill({ status: 404, json: { error: `no answer for ${url.pathname}` } });
      else await route.fulfill({ json: body });
    },
  );
  await page.goto(`${root}/e2e/chat-cards.html?heinzel=${pip}${unsteady ? "" : "&steady"}`);
  return { page, context, now };
}

async function opened(size = PHONE) {
  const { page, context, now } = await mounted(size, [DENTIST]);
  const yes = page.getByRole("button", { name: /^(Do it|Put it)/ }).first();
  await yes.waitFor();
  await page.waitForTimeout(900); // it has stood long enough to be read
  const box = await yes.boundingBox();
  const place = [box.x + box.width / 2, box.y + box.height / 2];
  const tap = () => page.touchscreen.tap(...place);
  const comes = async (actions) => {
    now.actions = actions;
    await page.evaluate(() => window.reread());
    await page.getByText(SWIMMING.values[0].value).first().waitFor({ state: "attached" });
  };
  return { page, context, now, tap, comes };
}

const walked = {};
// A card arrives while a draft fills the field. The short list can show only its beginning. After clearing
// the draft both buttons fit, even when keeping the newest line in place would leave them below the edge.
for (const viewport of [
  { width: 844, height: 390 },
  { width: 667, height: 375 },
]) {
  const { page, context, now } = await mounted({ ...PHONE, viewport }, []);
  const field = page.locator("[data-chat-field] textarea");
  await field.fill("A long draft that takes up several lines. ".repeat(24));
  now.actions = [
    {
      ...DENTIST,
      values: [
        ...DENTIST.values,
        ...[
          ["Start", "15:15"],
          ["End", "16:00"],
          ["Where", "School"],
        ].map(([name, value]) => ({ name, value, own: false, guessed: false })),
      ],
    },
  ];
  await page.evaluate(() => window.reread());
  await page.waitForFunction(() => {
    const card = document.querySelector("[data-asks-you]");
    return (
      card && card.getBoundingClientRect().top <= card.closest("[data-conversation]").getBoundingClientRect().top + 13
    );
  });
  const inView = () => {
    const list = document.querySelector("[data-conversation]");
    const { top, bottom } = list.getBoundingClientRect();
    const actions = [...list.querySelectorAll("[data-asks-you] [data-pane-action]")];
    return (
      actions.length >= 2 &&
      actions.every((item) => {
        const box = item.getBoundingClientRect();
        return box.top >= top && box.bottom <= bottom;
      })
    );
  };
  assert.equal(await page.evaluate(inView), false);
  await field.fill("");
  await page.waitForFunction(inView, null, { timeout: 5000 });
  assert.equal(await page.locator("[data-asks-you]").evaluate((card) => card.scrollWidth <= card.clientWidth), true);
  await context.close();
}

// The second card comes while the finger is on its way down, after the first one or before it.
for (const [name, actions] of [
  ["after", [DENTIST, SWIMMING]],
  ["before", [SWIMMING, DENTIST]],
]) {
  const { page, context, now, tap, comes } = await opened();
  await comes(actions);
  await tap();
  await page.waitForTimeout(300);
  walked[name] = [...now.approved];
  await context.close();
}
// A press, and the card that was below moves up to the pressed place, where the finger presses again at once.
{
  const { page, context, now, tap, comes } = await opened();
  await comes([DENTIST, SWIMMING]);
  await page.waitForTimeout(900);
  await tap();
  // The pressed card has become one line, and the other one may have moved up by now.
  await page
    .getByText(/^Done: /)
    .first()
    .waitFor();
  now.actions = [SWIMMING];
  await page.evaluate(() => window.reread());
  await page.waitForTimeout(100);
  await tap();
  await page.waitForTimeout(300);
  walked.again = [...now.approved];
  await context.close();
}
// A card comes, is in view with the frame it is drawn in, and is pressed a tenth of a second later.
for (const [name, size] of Object.entries({ phone: PHONE, desk: DESK })) {
  const { page, context, now } = await opened(size);
  now.actions = [];
  await page.evaluate(() => window.reread());
  const yes = page.getByRole("button", { name: /^(Do it|Put it)/ }).first();
  await yes.waitFor({ state: "detached" });
  await page.waitForTimeout(300);
  now.actions = [DENTIST];
  const came = page.evaluate(
    () =>
      new Promise((done) => {
        const look = () => {
          const card = document.querySelector("[data-asks-you]");
          if (!card) return requestAnimationFrame(look);
          const button = [...card.querySelectorAll("button")].find((one) => /^(Do|Put) it/.test(one.textContent));
          const { bottom } = button.getBoundingClientRect();
          done({ inView: bottom <= innerHeight, rests: button.hasAttribute("data-rests") });
        };
        look();
      }),
  );
  await page.evaluate(() => window.reread());
  walked[`${name} comes`] = await came;
  await page.waitForTimeout(100);
  const box = await yes.boundingBox();
  const place = [box.x + box.width / 2, box.y + box.height / 2];
  const looks = () =>
    yes.evaluate((button) => {
      const style = getComputedStyle(button);
      return {
        rests: button.hasAttribute("data-rests"),
        legible: style.opacity === "1",
        wait: style.cursor === "wait",
        marked:
          style.outlineStyle === "dashed" &&
          parseFloat(style.outlineWidth) >= 1 &&
          parseFloat(style.outlineOffset) < 0 &&
          style.outlineColor === style.color,
      };
    });
  const [before, cue] = [now.approved.length, await looks()];
  if (pictures) await page.screenshot({ path: `${pictures}/${engine}-${name}-rests.png` });
  await page.mouse.click(...place);
  await page.waitForTimeout(100);
  const sent = now.approved.length > before;
  if (!unsteady) {
    assert.ok(cue.legible, `${name}: the waiting label stays at full contrast`);
    assert.ok(sent || (cue.rests && cue.wait && cue.marked), `${name}: a press was lost on a button that looked ready`);
  }
  await page.waitForTimeout(700);
  if (!sent) {
    assert.deepEqual(
      await looks(),
      { rests: false, legible: true, wait: false, marked: false },
      `${name}: it is ready now, and looks so`,
    );
    if (pictures) await page.screenshot({ path: `${pictures}/${engine}-${name}-ready.png` });
    await page.mouse.click(...place);
    await page.waitForTimeout(300);
  }
  walked[name] = [...now.approved];
  assert.deepEqual(now.approved, ["a1"], `${name}: the press counts`);
  await context.close();
}
await browser.close();
await server.close();
console.log(JSON.stringify(walked));
for (const name of ["phone comes", "desk comes"]) assert.ok(walked[name].inView, `${name}: in view at once`);
for (const [name, approved] of Object.entries(walked).filter(([, one]) => Array.isArray(one)))
  assert.ok(!approved.includes("a2"), `${name}: a press went to the card that came: ${approved}`);
assert.deepEqual(walked.again, ["a1"], "the first press counts");
assert.deepEqual(errors, []);
