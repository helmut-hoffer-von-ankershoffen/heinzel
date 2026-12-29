// Everything about a Heinzel beside its look, changed elsewhere or in its chat, is new in every window without a press, a
// reload or a change of focus: a real hz, all parts of its page in one browser and in one of a phone's size. And
// a press in the look editor counts, right after an answer, while it is written and however slow hz is; and a Heinzel
// deleted for good leaves them all.
// Usage: node e2e/every-aspect.mjs LINK SESSION chromium|webkit; HZ_LOOK_PICTURES: a folder for pictures.
import assert from "node:assert/strict";
import { mkdirSync, writeFileSync } from "node:fs";
import { chromium, webkit } from "playwright-core";
import { heinzelComposer, openAppWithSetupClosed } from "./chat-ready.mjs";
import { scaled } from "./timing.mjs";

const [link, session, engine = "chromium"] = process.argv.slice(2);
const hz = new URL(link);
const token = decodeURIComponent(/(?:^#|&)token=([^&]+)/.exec(hz.hash)?.[1] ?? "");
const pictures = process.env.HZ_LOOK_PICTURES;
if (pictures) mkdirSync(pictures, { recursive: true });
/** The list is read again after twenty seconds at the earliest: what is there before came by the news. */
const MOST_MS = 2_000;
/** So long a slow press is on its way: longer than the Heinzel takes for its own change here. */
const SLOW_MS = 1_500;

const ask = async (path, body) => {
  const headers = { Authorization: `Bearer ${token}`, "Content-Type": "application/json" };
  const sent = body && { method: "POST", body: JSON.stringify(body) };
  const answer = await fetch(`${hz.origin}/api/heinzel/${path}`, { headers, ...sent });
  assert.equal(answer.status, 200, `${path}: ${answer.status} ${answer.status === 200 ? "" : await answer.text()}`);
  return answer.json();
};
const own = (path, body) => ask(path, { session_id: session, ...body });
const once = (path, body) => own(path, { request_id: crypto.randomUUID(), ...body });
const now = () => ask(`session?session_id=${session}`);
/** In its chat, from another device: its AI makes this call. */
async function does(tool, words) {
  const request_id = crypto.randomUUID();
  await own("chat", { request_id, message: `call ${tool} with ${JSON.stringify(words)}` });
  await own("answer-chat", { request_id });
}

const browser = await { chromium, webkit }[engine].launch({ headless: true });
const errors = [];
const open = async (context, path) => {
  const page = await context.newPage();
  page.setDefaultTimeout(scaled(20_000));
  page.on("pageerror", (error) => errors.push(String(error)));
  const url = new URL(link);
  [url.pathname, url.search = ""] = path.split("?");
  await openAppWithSetupClosed(page, url);
  return page;
};
const pause = (ms) => new Promise((done) => setTimeout(done, ms));
const took = {};
let shown = {};
/** Change it, and see it at each of these places; how long the last one took after hz had answered. */
async function seen(what, change, places) {
  await pause(700);
  await change();
  const began = Date.now();
  await Promise.all(
    Object.entries(places).map(([where, place]) =>
      place
        .first()
        .waitFor({ state: "attached", timeout: scaled(MOST_MS) })
        .catch(async () => {
          if (pictures)
            await shown[where].screenshot({
              path: `${pictures}/failed-${what}-${where}-${engine}.png`,
              fullPage: true,
            });
          assert.fail(`${what}: not in ${where} after ${MOST_MS} ms`);
        }),
    ),
  );
  took[what] = Date.now() - began;
}

try {
  const desk = await browser.newContext({ serviceWorkers: "block", viewport: { width: 1280, height: 900 } });
  const small = await browser.newContext({
    ...{ serviceWorkers: "block", viewport: { width: 390, height: 844 }, hasTouch: true },
    ...(engine === "chromium" && { isMobile: true }),
  });
  const page = `/heinzel/${session}`;
  shown = {
    mine: await open(desk, `${page}?chat=${session}`),
    second: await open(desk, page),
    phone: await open(small, page),
    now: await open(desk, `${page}?inside=now`),
    phoneNow: await open(small, `${page}?inside=now`),
    crew: await open(desk, `${page}?inside=crew`),
  };
  const { mine } = shown;
  const main = Object.fromEntries(Object.entries(shown).map(([where, one]) => [where, one.getByRole("main")]));
  /** The same words on these pages. */
  const words = (text, ...where) => Object.fromEntries(where.map((one) => [one, main[one].getByText(text)]));
  const everywhere = Object.keys(shown);
  /** Who it is and what it does stands in "Customize"; what it does now and its mood in "Now". */
  const [customize, today] = [
    ["mine", "second", "phone"],
    ["now", "phoneNow"],
  ];

  const { profile_revision: expected_revision, appearance } = await now();
  await seen("name", () => once("profile", { expected_revision, appearance, name: "Fritz" }), {
    ...Object.fromEntries(everywhere.map((one) => [one, main[one].getByRole("heading", { level: 1, name: "Fritz" })])),
  });
  await seen(
    "role",
    () => own("set-role", { role: "Looks after the garden." }),
    words("Looks after the garden", ...customize),
  );
  await seen(
    "job",
    () => own("save-job", { task: "Water the fern.", title: "Fern", at: ["08:00"] }),
    words("Fern", ...customize),
  );
  await seen(
    "checklist",
    () => own("todo-change", { do: "add", what: "Trim the hedge" }),
    words("Trim the hedge", ...today),
  );
  await seen("topic", () => own("topic-follow", { topic: "tulips" }), words("#tulips", "crew"));
  await seen("tags", () => does("heinzel_change", { tags: ["hedgehog"] }), words("hedgehog", ...customize));
  const mood = { says: "The rain is back, a little pity.", step: "down", why: "Rain" };
  await seen("mood", () => does("mood_set", mood), words(mood.says, ...today));
  // Each says how it thinks behind the line about its AI.
  for (const one of customize) await main[one].getByRole("button", { name: /thinks with/i }).click();
  const hard = "For hard things. Takes longer, and costs more.";
  await seen("level", () => once("set-level", { level: "high" }), words(hard, ...customize));
  const { changes } = await ask(`changes?session_id=${session}`);
  assert.ok(changes.length > 3, "each of them stands in the list of changes");

  // A skill stands on a page of its own.
  shown.skills = await open(desk, "/heinzel/skills");
  const skill = { text: "1. Look.", description: "Prune the roses. Use it in spring." };
  await seen("skill", () => ask("skill-save", { name: "prune-the-roses", new: true, ...skill }), {
    skills: shown.skills.getByRole("main").getByText("Prune the roses", { exact: true }),
  });
  if (pictures)
    for (const [where, one] of Object.entries(shown))
      await one.screenshot({ path: `${pictures}/aspects-${where}-${engine}.png`, fullPage: true });

  // The chat says a new hat, and the next moment the person presses another one beside it.
  const refused = [];
  mine.on("response", (one) => {
    if (one.url().endsWith("/api/heinzel/profile") && !one.ok()) refused.push(one.status());
  });
  /** Where the next press is held up: on its way to hz, or hz's answer on its way back. */
  let slow = "";
  await mine.route("**/api/heinzel/profile", async (route) => {
    const held = slow;
    if (held === "way") await pause(SLOW_MS);
    const response = await route.fetch();
    if (held === "answer") await pause(SLOW_MS);
    await route.fulfill({ response });
  });
  await main.mine.getByRole("button", { name: "Change the look", exact: true }).click();
  const composer = heinzelComposer(mine);
  /** Press this colour, and wait until hz has answered this very press; what stands then is no matter of time. */
  const presses = async (part, colour) => {
    const wanted = colour.toLowerCase();
    const answered = mine.waitForResponse((one) => {
      if (!one.url().endsWith("/api/heinzel/profile")) return false;
      const { parts, appearance: look } = one.request().postDataJSON();
      return parts.includes(part) && look[part] === wanted;
    });
    await main.mine.getByRole("radio", { name: colour, exact: true }).first().click();
    const answer = await answered;
    assert.equal(answer.status(), 200, `hz takes the press on ${colour}`);
    assert.equal((await answer.json()).appearance[part], wanted, `hz's answer to the press has ${colour}`);
  };
  /** Its look in hz, and on the page in every window. */
  const wears = async (look, when) => {
    const { appearance: has } = await now();
    for (const [part, colour] of Object.entries(look)) assert.equal(has[part], colour, `${when}: the ${part} in hz`);
    const drawn = Object.entries(look).map(([part, colour]) => `[data-${part}="${colour}"]`);
    for (const where of customize)
      await main[where]
        .locator(`header svg${drawn.join("")}`)
        .first()
        .waitFor({ timeout: scaled(MOST_MS) })
        .catch(() => assert.fail(`${where}: ${when}`));
  };
  for (const [said, hat, held = ""] of [
    ["blue", "Teal"],
    ["rust", "Green"],
    ["blue", "Ochre"],
    ["rust", "Purple"],
    ["blue", "Teal"],
    ["rust", "Green", "way"],
    ["blue", "Ochre", "answer"],
  ]) {
    const lines = chatLines(mine);
    const before = await lines.count();
    slow = held;
    await composer.fill(`make it ${said}`);
    await composer.press("Enter");
    await lines.nth(before).waitFor();
    await presses("hat", hat);
    const when = `the press after “make it ${said}”${held && `, slow: ${held}`}`;
    await wears({ hat: hat.toLowerCase() }, when);
    await pause(1_000); // the answer has ended, and what it made the windows read is there: nothing takes it back
    await wears({ hat: hat.toLowerCase() }, `a second later, ${when}`);
  }
  // A shirt, pressed while the Heinzel has not changed its hat yet: both stay.
  await main.mine.getByRole("radio", { name: "Shirt", exact: true }).click();
  for (const [said, shirt, held] of [
    ["rust", "Green", ""],
    ["blue", "Rose", "way"],
    ["rust", "Green", "answer"],
  ]) {
    const lines = chatLines(mine);
    const before = await lines.count();
    slow = held;
    await composer.fill(`make it ${said}`);
    await composer.press("Enter");
    await presses("shirt", shirt);
    await lines.nth(before).waitFor();
    await wears({ hat: said, shirt: shirt.toLowerCase() }, `“make it ${said}” and a shirt${held && `, slow: ${held}`}`);
  }
  assert.deepEqual(refused, [], "no press is refused");

  // Deleted for good: its page says that nobody is there, and no list has it.
  await seen("deleted", () => own("delete-for-good", { cannot_be_undone: true }), {
    ...Object.fromEntries(everywhere.map((one) => [one, main[one].getByRole("alert")])),
  });
  assert.deepEqual((await ask("sessions")).sessions, []);
  assert.deepEqual(errors, []);
  if (pictures) writeFileSync(`${pictures}/aspects-${engine}.json`, JSON.stringify(took));
  console.log(JSON.stringify(took));
} catch (error) {
  process.stderr.write(
    `${JSON.stringify(took)}\n${String(error?.stack ?? error).replaceAll(token, "<redacted-session>")}\n${errors.join("\n")}\n`,
  );
  process.exitCode = 1;
} finally {
  await browser.close();
}

/** hz's own lines about a new look. */
function chatLines(page) {
  return page.locator("[data-message-speaker=heinzel]").getByText(/looks different now/);
}
