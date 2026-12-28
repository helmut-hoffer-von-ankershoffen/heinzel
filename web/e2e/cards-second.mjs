// A second card comes, or moves up, under a finger that is about to press or has just pressed: no press on that place
// goes to a card its person has not read. The real chat with made-up answers on a phone, with taps, in Chromium and
// WebKit. Usage: node e2e/cards-second.mjs chromium|webkit [unsteady] (without the app's guard, to see what it holds).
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
await server.listen();
const root = server.resolvedUrls.local[0].replace(/\/$/, "");
const browser = await { chromium, webkit }[engine].launch({ headless: true });
const errors = [];

async function opened() {
  const context = await browser.newContext({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true });
  const page = await context.newPage();
  page.on("pageerror", (error) => errors.push(String(error)));
  const { now, answers } = hz();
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
await browser.close();
await server.close();
console.log(JSON.stringify(walked));
for (const [name, approved] of Object.entries(walked))
  assert.ok(!approved.includes("a2"), `${name}: a press went to the card that came: ${approved}`);
assert.deepEqual(walked.again, ["a1"], "the first press counts");
assert.deepEqual(errors, []);
