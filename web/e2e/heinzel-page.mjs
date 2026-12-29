// "Inside NAME" large, at the address of a Heinzel, and the first minute with a new one: the real pages with local API fakes, in Chromium and WebKit
// on a phone (with taps), a tablet and a desk, light and dark. Every state is looked at with axe, for its width and for
// targets of a finger; then a time, a switch and a look are changed, by hand and with the keyboard alone, and a new
// Heinzel is made with its first message. HZ_PAGE_PICTURES: a folder for pictures; HZ_PAGE_ONLY: one engine and width,
// such as `webkit-390`.
import assert from "node:assert/strict";
import { mkdirSync, readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { chromium, webkit } from "playwright-core";
import { helmi, madeUpHz, NO_AI, STATES } from "./heinzel-page-hz.mjs";
import { pageRests } from "./page-rests.mjs";
import { scaled } from "./timing.mjs";
import { journeyServer } from "./vite-server.mjs";

const require = createRequire(import.meta.url);
const axe = readFileSync(require.resolve("axe-core/axe.min.js"), "utf8");
const pictures = process.env.HZ_PAGE_PICTURES;
const only = process.argv[2] ?? process.env.HZ_PAGE_ONLY;
if (pictures) mkdirSync(pictures, { recursive: true });
const PAGE = `/heinzel/${helmi}`;
/** What no page of a Heinzel says any more. */
const GONE =
  /Nobody has said it yet|nobody is there to ask|Not possible here|Dummy|As set in Settings|fixed rule|Queued|last approved|Follow theme|Age default|row above/;

async function opened({ browser, engine, width, mode }, state, at = PAGE) {
  const phone = width < 700;
  const hz = madeUpHz(state);
  const context = await browser.newContext({
    viewport: { width, height: phone ? 844 : width < 1000 ? 1180 : 900 },
    timezoneId: "Europe/Berlin",
    ...(width < 1000 ? { hasTouch: true, isMobile: true } : {}),
  });
  const page = await context.newPage();
  page.setDefaultTimeout(scaled(15_000));
  const errors = [];
  page.on("pageerror", (error) => errors.push(String(error)));
  await hz.serve(page);
  await page.goto(`${base}/e2e/heinzel-page.html?mode=${mode}&at=${encodeURIComponent(at)}`);
  await pageRests(page);
  const press = (target) => (width < 1000 ? target.tap() : target.click());
  /** It reads right, fits, and every button is large enough. */
  const sound = async (name) => {
    if (pictures) console.error(`${engine} ${width} ${mode}: ${name}`);
    // What turns while something runs never ends, so only what does end is waited for.
    await page.evaluate(() =>
      Promise.all(
        document
          .getAnimations()
          .filter((one) => one.effect?.getComputedTiming().endTime !== Number.POSITIVE_INFINITY)
          .map((one) => one.finished.catch(() => null)),
      ),
    );
    if (pictures) await page.getByText("Loading…", { exact: true }).waitFor({ state: "detached" });
    if (pictures) await page.screenshot({ path: `${pictures}/${name}-${engine}-${width}-${mode}.png`, fullPage: true });
    await page.evaluate(axe);
    const violations = await page.evaluate(async () => {
      const found = await window.axe.run(document.body, {
        runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"] },
      });
      return found.violations.map((item) => `${item.id}: ${item.nodes.map((n) => n.target.join(" ")).join("; ")}`);
    });
    assert.deepEqual(violations, [], `axe on ${name}`);
    const found = await page.evaluate((fingers) => {
      const shown = (one) => one.checkVisibility({ visibilityProperty: true }) && !one.closest(".sr-only");
      const words = (one) => one.getAttribute("aria-label") ?? (one.textContent || one.getAttribute("role"));
      /** A finger 21 px above and below its middle still meets it: a switch looks 24 px high and takes 44. */
      const takes = (one) => {
        one.scrollIntoView({ block: "center" });
        const { left, top, width, height } = one.getBoundingClientRect();
        return [-21, 21].every((far) =>
          one.contains(document.elementFromPoint(left + width / 2, top + height / 2 + far)),
        );
      };
      return {
        wide: [...document.querySelectorAll("body *")]
          // The net draws on a sheet of its own, cut off by its frame; the frame has to fit like everything else.
          .filter((one) => !one.parentElement.closest(".react-flow"))
          .filter((one) => shown(one) && one.getBoundingClientRect().right > innerWidth + 0.5)
          .map(words),
        small: fingers
          ? [...document.querySelectorAll("button, select, input:not([type=checkbox], [type=radio]), summary")]
              // A dot of the net is small, and a press beside it is its (`NEAR` in Net.tsx): the walk `crew` does that.
              .filter((one) => !one.matches("[data-net-dot]"))
              .filter((one) => shown(one) && one.getBoundingClientRect().height < 43.5 && !takes(one))
              .map(words)
          : [],
      };
    }, width < 1000);
    assert.deepEqual(found, { wide: [], small: [] }, `${name} fits and can be pressed`);
    assert.doesNotMatch(await page.locator("main").textContent(), GONE);
  };
  const sent = (path) => hz.presses.filter(([to]) => to === path).map(([, body]) => body);
  /** hz has it: `count` presses on `path`, the last one with `wanted` in it. */
  const got = async (path, wanted, count = 1) => {
    const until = Date.now() + scaled(10_000);
    while (sent(path).length < count && Date.now() < until) await page.waitForTimeout(40);
    assert.equal(sent(path).length, count, path);
    const last = sent(path).at(-1);
    assert.deepEqual(Object.fromEntries(Object.keys(wanted).map((key) => [key, last[key]])), wanted);
  };
  const close = async () => {
    assert.deepEqual(errors, []);
    await context.close();
  };
  return { page, press, sound, got, sent, close };
}

/** The tab that shows a state, where that isn't "Customize". */
const IN = { runs: "now", life: "done" };
/** Each state says who it is, and what is the matter with it only once. */
async function states(options) {
  const says = {
    new: [
      "Nothing yet. Helmi only answers when you write. Try one, or tell Helmi in the chat:",
      "Look in on this chat every five minutes",
      "Helmi asks before looking at anything",
    ],
    three: [
      "Every day · next: ",
      "Off until you switch it on",
      "What Helmi works with",
      "Helmi may look at your calendars",
    ],
    reminder: ["Reminds you to send the choir the plan", "Thinks back on its day"],
    rules: [
      "Warn me about frost",
      "When either it is below 0 °C at home (until above 2 °C) or it is below 0 °C at work (until above 2 °C)",
      "Sagt dir, ob der Garten dich braucht, jedes Mal, wenn es beginnt oder endet, dass",
      "Helmi asks you something",
    ],
    runs: ["Inside Helmi", "At work", "Count the words in all notes", "Clean up the shopping list"],
    mind: ["What Helmi remembers", "Helmi alerts you at once to “Mail from the school”", "Helmi can use 3 skills"],
    life: ["Born on 3 November", "Lives on Mac mini.", "History: set up with “What is on today”"],
    asks: ["Helmi asks you something", "Answer in the chat", "Every day · next: "],
    broken: [NO_AI, "What Helmi does by itself", "Waits until you sign in · Every day"],
    retired: ["Helmi is retired. Everything Helmi did is still here.", "Bring Helmi back", "What Helmi did by itself"],
  };
  for (const state of Object.keys(STATES)) {
    const { page, press, sound, close } = await opened(
      options,
      state,
      IN[state] ? `${PAGE}?inside=${IN[state]}` : PAGE,
    );
    for (const words of says[state]) {
      const found = page.getByText(words, { exact: false });
      await found.first().waitFor();
    }
    if (state === "broken") {
      assert.equal(await page.getByText(NO_AI, { exact: false }).count(), 1, "what is wrong is said once");
      assert.equal(await page.getByText("On", { exact: true }).count(), 0, "nothing is on that nobody does");
    }
    if (state === "reminder") {
      assert.equal(await page.getByText("Nothing yet", { exact: false }).count(), 0, "a reminder is something");
      const rows = page.getByRole("region", { name: "What Helmi does by itself" }).getByRole("listitem");
      assert.match(await rows.last().textContent(), /Thinks back/, "what comes every night stands last");
    }
    if (state === "life") {
      await page.getByRole("button", { name: "Helmi's life so far" }).waitFor();
      await press(page.getByRole("tab", { name: "Crew" }));
      await page.locator('[data-address*="inside=crew"]').waitFor({ state: "attached" });
      await press(page.getByRole("tab", { name: "Done" }));
      await page.locator('[data-address*="inside=done"]').waitFor({ state: "attached" });
      await page.getByRole("button", { name: "Helmi's life so far" }).waitFor();
    }
    if (state === "retired") {
      assert.equal(await page.getByRole("switch").count(), 0);
      // Only what it did is left, and one tab alone draws no row.
      assert.equal(await page.getByRole("tab").count(), 0);
    }
    await sound(state);
    await close();
  }
}

/** Mornings at seven, no dinners for a while, a blue hat, and what stands behind the last press. */
async function changes(options) {
  const { page, press, sound, got, close } = await opened(options, "three");
  await press(page.getByRole("button", { name: "09:00, change the time of What is on today" }));
  await page.getByLabel("At what time?").fill("07:00");
  await sound("time");
  await press(page.getByRole("button", { name: "Done" }));
  await got("/api/heinzel/save-job", { job_id: "job-day", at: ["07:00"], days: [], today: true });
  await page.getByRole("button", { name: "07:00, change the time of What is on today" }).waitFor();
  await page.getByText("Every day · next: tomorrow at 07:00").waitFor();

  await press(page.getByRole("switch", { name: "Dinners for the week" }));
  await got("/api/heinzel/pause-job", { job_id: "job-dinners" });
  await page.getByText("Off until you switch it on · Sundays").waitFor();

  await press(page.getByRole("button", { name: "Change the look" }));
  await press(page.getByRole("radio", { name: "Change the hat" }));
  await press(page.getByRole("radiogroup", { name: "Hat" }).getByRole("radio", { name: "Blue" }));
  await got("/api/heinzel/profile", { name: "Helmi", expected_revision: 1 });
  await page.getByRole("button", { name: "Undo" }).waitFor();
  await sound("look");
  await press(page.getByRole("button", { name: "Done" }));

  await press(page.getByRole("button", { name: /^What is on today/ }));
  await page.getByRole("textbox", { name: "What should Helmi do?" }).waitFor();
  await sound("row");
  await press(page.getByRole("button", { name: /^Helmi may look at your calendars/ }));
  await page.getByText("Ada and Family", { exact: false }).waitFor();
  await press(page.getByRole("button", { name: /^Helmi thinks with Claude/ }));
  await page.getByRole("radiogroup", { name: "How hard it thinks" }).waitFor();
  await press(page.getByRole("button", { name: "Your subscription to Claude pays for Helmi" }));
  await page.getByText("about 52 cents for 12 runs").waitFor();
  await page.getByRole("button", { name: "Retire Helmi", exact: true }).waitFor();
  await sound("open");
  await close();
}

/** An example is done at one press, with the question for what it needs; Undo takes it back. */
async function example(options) {
  const { page, press, sound, got, sent, close } = await opened(options, "new");
  await press(page.getByRole("button", { name: "Every morning at 7: what is on today" }));
  await got("/api/heinzel/save-job", { title: "What is on today", at: ["07:00"], days: [] });
  await got("/api/heinzel/ask-access", { access: { may: [{ kind: "read", data: "calendar", answers: false }] } });
  await page.getByText("Helmi does this from now on.").waitFor();
  await page.getByText("Every day · next: tomorrow at 07:00").waitFor();
  await page.getByRole("button", { name: "Answer in the chat" }).waitFor();
  await sound("example");
  await press(page.getByRole("button", { name: /^Undo: / }));
  await got("/api/heinzel/undo-change", { change_id: "change-1" });
  await page.getByRole("button", { name: "Every morning at 7: one good thought for the day" }).waitFor();
  assert.equal(sent("/api/heinzel/chat").length, 0, "no message goes out");
  await close();
}

/** What it remembers is read at one press and changed on the spot. */
async function mind(options) {
  const { page, press, got, close } = await opened(options, "mind");
  await press(page.getByRole("button", { name: "What Helmi remembers" }));
  await press(page.getByRole("button", { name: /^What Helmi learned\s*The bins go out/ }));
  await press(page.getByRole("button", { name: "Change it" }));
  await page.getByRole("textbox", { name: "What Helmi learned" }).fill("The bins go out on Monday evening.");
  await press(page.getByRole("button", { name: "Save", exact: true }));
  await got("/api/heinzel/note-section-save", {
    heading: "What I learned",
    text: "The bins go out on Monday evening.",
    before: "The bins go out on Tuesday evening.",
  });
  await page.getByText("The bins go out on Monday evening.").waitFor();
  await close();
}

/** A trigger is read as a sentence, opened as an expression with its values, and turned to a schedule and back. */
async function rules(options) {
  const { page, press, sound, got, sent, close } = await opened(options, "rules");
  const job = page.locator('[data-comes="job-frost"]');
  await press(job.getByRole("button", { name: /^Warn me about frost/ }));
  await press(job.getByRole("button", { name: "Show the rule: Warn me about frost" }));
  await job.getByText("OR degrees at Work less 0, back 2").waitFor();
  await job.getByText(/^Now -2 °C: true, since /).waitFor();
  await job.getByText(/It did not run: it turned while the task was paused/).waitFor();
  await sound("rule");
  await press(job.getByRole("radio", { name: "On a schedule" }));
  await got("/api/heinzel/task-runs-on", { task_id: "job-frost", side: "schedule" });
  await job.getByRole("button", { name: "07:00, change the time of Warn me about frost" }).waitFor();
  assert.equal(await job.getByRole("button", { name: /^Show the rule/ }).count(), 0, "a schedule has no rule to show");
  await sound("rule-schedule");
  await press(job.getByRole("radio", { name: "On a trigger" }));
  await got("/api/heinzel/task-runs-on", { side: "trigger" }, 2);
  await job.getByRole("button", { name: /^Show the rule/ }).waitFor();

  // Twelve parts in three brackets, one part a line, in German.
  const own = page.locator('[data-comes="own-garden"]');
  await press(own.getByText(/^Sagt dir, ob der Garten dich braucht/));
  await press(own.getByRole("button", { name: "Show the rule: Sagt dir, ob der Garten dich braucht" }));
  await own.getByText("AND near at Work is no").waitFor();
  assert.equal(
    await own
      .getByRole("list", { name: /^It runs when this becomes true, and/ })
      .locator("li")
      .count(),
    18,
  );
  await own.getByText("Now no: not true, so with NOT it counts").first().waitFor();
  await sound("rule-deep");
  await press(own.getByRole("button", { name: /^Do it now: / }));
  await got("/api/heinzel/run-own-entry-now", { entry_id: "own-garden" });
  await own.getByText("Nothing in the garden needs you.").waitFor();
  // It never had times: they are said in the chat, in the language of the task.
  await press(own.getByRole("radio", { name: "On a schedule" }));
  await page.locator("html[data-chat=open]").waitFor();
  assert.match(
    await page.evaluate(() => JSON.stringify({ ...sessionStorage })),
    /Lass „Sagt dir, ob der Garten dich braucht“ statt auf einen Auslöser nach Zeitplan laufen: /,
  );
  assert.equal(sent("/api/heinzel/task-runs-on").length, 2);
  // The question beside it has the rule, too, and no values before a yes.
  const card = page.getByRole("complementary", { name: "Chat" });
  await press(card.getByText("Show the rule", { exact: true }));
  await card.getByText("The values stand here once you said yes.").waitFor();
  await sound("rule-card");
  await close();
}

/** What it may alert to stands in one line, and is taken back behind it. */
async function alerts(options) {
  const { page, press, sound, got, close } = await opened(options, "mind");
  await press(page.getByRole("button", { name: "Helmi alerts you at once to “Mail from the school”" }));
  await page.getByText("Also outside your working hours").waitFor();
  await sound("alerts");
  await press(page.getByRole("button", { name: "Take it back: Mail from the school" }));
  await got("/api/heinzel/end-alert-right", { right_id: "right-1" });
  await page.getByRole("button", { name: "Helmi brings nothing up on your screen any more" }).waitFor();
  await close();
}

/** Its skills are one line that an address opens; behind it each unfolds in place, apart from its switch. */
async function skills(options) {
  const { page, press, sound, close } = await opened(options, "mind", `${PAGE}?open=skills`);
  await page.getByRole("button", { name: "Helmi can use 3 skills and wrote 3 of them", expanded: true }).waitFor();
  await page.getByRole("switch", { name: "Guests" }).waitFor();
  await press(page.getByRole("button", { name: /^Bread.*used once, yesterday$/ }));
  await page.getByText("Reason: You showed me how. Helmi's own idea.").waitFor();
  await page.getByRole("button", { name: "Where you said it" }).waitFor();
  await sound("skills");
  await close();
}

/** Who it talks with and which topics it follows: read once its tab is open, and nowhere else on the page. */
async function crew(options) {
  const { page, press, sound, got, sent, close } = await opened(options, "three");
  await page.getByRole("heading", { name: "What Helmi works with" }).waitFor();
  assert.equal(await page.getByText("#choir").count(), 0, "a topic stands only in the tab Crew");
  await press(page.getByRole("tab", { name: "Crew" }));
  await page.locator('[data-address*="inside=crew"]').waitFor({ state: "attached" });
  const talks = page.getByRole("region", { name: "Who it talks with", exact: true });
  await talks.getByRole("button", { name: /^Nele/ }).first().waitFor();
  await page.getByText("#choir").first().waitFor();
  await sound("crew");
  await press(talks.getByRole("button", { name: /^Nele/ }).first());
  await talks.getByText("Can you sing on Tuesday?").waitFor();
  await press(talks.getByRole("radio", { name: "Picture" }));
  await talks.locator('[data-net-dot][aria-label^="Nele,"]').waitFor();
  await sound("crew-net");
  assert.doesNotMatch(await page.locator("main").textContent(), /\d [AP]M/, "every time is on the 24-hour clock");
  // Beside the dot, as a finger lands.
  const dot = talks.locator('[data-net-dot][aria-label^="Nele,"]');
  await dot.evaluate((node) => node.scrollIntoView({ block: "center" })); // the head stands over the top
  await page.waitForTimeout(300);
  const { x, y, width } = await dot.boundingBox();
  const beside = [x + width / 2 - 21, y + width / 2];
  await (options.width < 1000 ? page.touchscreen.tap(...beside) : page.mouse.click(...beside));
  await talks.getByText("In the middle: Nele").waitFor();
  await press(page.getByRole("button", { name: "Stop following #choir" }));
  await got("/api/heinzel/topic-follow", { topic: "choir", stop: true });
  assert.equal(sent("/api/heinzel/chat").length, 0);
  await close();
}

/** What runs is stopped with one press each, and then the tab says that nothing runs. */
async function stop(options) {
  const { page, press, got, close } = await opened(options, "runs", `${PAGE}?inside=now`);
  await press(page.getByRole("button", { name: "Stop: Count the words in all notes" }));
  await got("/api/heinzel/command-stop", { command: "c-count" });
  await page.getByRole("button", { name: "Stop: Count the words in all notes" }).waitFor({ state: "detached" });
  await press(page.getByRole("button", { name: "Stop: Clean up the shopping list" }));
  await page.getByText("Nothing is running beside the talk.").waitFor();
  await close();
}

/** What should change is said in its chat, which one press opens: there is no second field for it here. */
async function chat(options) {
  const { page, press, sent, close } = await opened(options, "three");
  await page.getByRole("heading", { name: "What Helmi does by itself" }).waitFor();
  assert.equal(await page.getByRole("textbox").count(), 0, "one writes in the chat");
  await press(page.getByRole("button", { name: options.width < 1000 ? "To the chat" : "Write to Helmi" }));
  await page.locator("html[data-chat=open]").waitFor();
  await page.locator('[data-address*="chat=hz-"]').waitFor({ state: "attached" });
  assert.equal(sent("/api/heinzel/chat").length, 0);
  await close();
}

/** Its question stands once, in the chat; one press leads there, and the page says so at once when it is answered. */
async function yes(options) {
  const { page, press, got, close } = await opened(options, "asks");
  await page.getByText("Helmi asks before looking at anything").waitFor();
  assert.equal(await page.locator("main").getByRole("button", { name: "Allow" }).count(), 0, "no second card");
  await press(page.getByRole("button", { name: "Answer in the chat" }));
  await press(page.getByRole("complementary", { name: "Chat" }).getByRole("button", { name: "Allow" }));
  await got("/api/heinzel/answer-ask", { yes: true });
  await page.getByText("Helmi may look at your calendars").waitFor({ state: "attached" });
  await close();
}

/** One press on "New Heinzel", one on an example: it is there, on its own page, and does that. */
async function another(options) {
  const { page, press, sound, got, sent, close } = await opened(options, "three", "/heinzel");
  await press(page.getByRole("button", { name: "New Heinzel" }));
  const box = page.getByRole("textbox", { name: "What should Fritz do for you?" });
  await box.waitFor();
  await sound("another");
  assert.equal(sent("/api/heinzel/new-chat").length, 0, "nobody is made by looking");
  await press(page.getByRole("button", { name: "Every morning at 7: one good thought for the day" }));
  await got("/api/heinzel/new-chat", { name: "Fritz" });
  await got("/api/heinzel/save-job", { title: "A good thought", at: ["07:00"] });
  await page.getByRole("heading", { level: 1, name: "Inside Fritz" }).waitFor();
  await page.getByText("Fritz does this from now on.").waitFor();
  await page.getByRole("button", { name: /^Undo: / }).waitFor();
  await sound("made");
  await close();
}

/** From the list of Heinzels to the next seven days, and from a line there to that job, open on the page. */
async function week(options) {
  const { page, press, sound, close } = await opened(options, "three", "/heinzel");
  await press(page.getByRole("button", { name: "The next 7 days" }));
  await page.getByRole("region", { name: "Tomorrow" }).waitFor();
  await page.getByText("Paused, so it does not come").waitFor();
  await page.getByRole("region", { name: "At no fixed time" }).getByText("when it rains", { exact: false }).waitFor();
  assert.equal(await page.getByRole("link", { name: /Thinks back/ }).count(), 0, "what every Heinzel does is no line");
  await sound("week");
  await press(page.getByRole("link", { name: /Dinners for the week/ }));
  await page.getByRole("textbox", { name: "What should Helmi do?" }).waitFor();
  const row = page.locator('[data-comes="job-dinners"]');
  await page.waitForFunction(() => {
    const box = document.querySelector('[data-comes="job-dinners"]').getBoundingClientRect();
    return box.top >= 0 && box.top < innerHeight;
  });
  assert.equal(await row.getByRole("button", { name: /^Dinners/ }).getAttribute("aria-expanded"), "true");
  await close();
}

/** Mornings at seven, without a pointer. */
async function keyboard(options) {
  const { page, got, close } = await opened(options, "three");
  // Safari's Tab goes to every control with Option.
  const tab = options.engine === "webkit" ? "Alt+Tab" : "Tab";
  const reach = async (name) => {
    for (let left = 40; left > 0; left--) {
      await page.keyboard.press(tab);
      const at = await page.evaluate(() => {
        const one = document.activeElement;
        return one?.getAttribute("aria-label") ?? one?.labels?.[0]?.textContent ?? one?.textContent ?? "";
      });
      if (at.includes(name)) {
        const ring = await page.evaluate(() => getComputedStyle(document.activeElement).outlineStyle);
        assert.notEqual(ring, "none", `${name} shows where the keyboard is`);
        return;
      }
    }
    assert.fail(`the keyboard never came to ${name}`);
  };
  await page.getByRole("heading", { level: 1, name: "Inside Helmi" }).waitFor();
  await page.waitForFunction(() => document.activeElement?.tagName === "H1");
  await reach("change the time of What is on today");
  await page.keyboard.press("Enter");
  await page.waitForFunction(() => document.activeElement?.type === "time");
  await page.getByLabel("At what time?").fill("07:00");
  await page.keyboard.press("Enter");
  await got("/api/heinzel/save-job", { at: ["07:00"] });
  await page.waitForFunction(() => document.activeElement?.getAttribute("aria-label")?.startsWith("07:00"));
  await reach("What is on today");
  await page.keyboard.press("Enter");
  await page.getByRole("textbox", { name: "What should Helmi do?" }).waitFor();
  await close();
}

const server = await journeyServer("heinzel-page");
await server.listen();
const base = server.resolvedUrls.local[0].replace(/\/$/, "");
const outcomes = [];
try {
  for (const [engine, launcher] of [
    ["chromium", chromium],
    ["webkit", webkit],
  ]) {
    const widths = [390, 820, 1280].filter((width) => !only || only.split(",").includes(`${engine}-${width}`));
    if (widths.length === 0) continue;
    const browser = await launcher.launch();
    try {
      for (const width of widths)
        for (const mode of ["light", "dark"]) {
          const options = { browser, engine, width, mode };
          try {
            await states(options);
            // The colours are looked at in every state; what a press does is the same in both.
            const once = (mode === "light") === (width !== 820);
            for (const walk of [changes, another, example, chat, stop, mind, skills, alerts, rules, crew, week])
              if (pictures || once) await walk(options);
            if (once) await yes(options);
            if (once && width === 1280) await keyboard(options);
          } catch (error) {
            const page = browser.contexts().at(-1)?.pages().at(-1);
            console.error(`${engine} ${width} ${mode} stood at: ${await page?.locator("main").textContent()}`);
            throw error;
          }
          outcomes.push({ browser: engine, width, mode });
        }
    } finally {
      await browser.close();
    }
  }
  console.log(JSON.stringify(outcomes));
} finally {
  await server.close();
}
