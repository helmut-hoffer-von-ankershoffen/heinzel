// What Heinzels do together, as the person sees it: the messages between them in each one's chat, and the line above
// the message box for what runs. The whole app with made-up answers (crew-answers.mjs), in Chromium and WebKit at 390
// and 820, light and dark, with axe on every state. HZ_CREW_PICTURES: a folder for pictures; HZ_CREW_ONLY: engines and
// widths, `chromium-390`; HZ_CREW_WALK: one walk; HZ_CREW_MODE: light or dark.
import assert from "node:assert/strict";
import { mkdirSync, readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { chromium, webkit } from "playwright-core";
import { ago, COMMANDS, crewAnswers, helmi, nele, TODO } from "./crew-answers.mjs";
import { netAnswers } from "./net-answers.mjs";
import { notesAnswers, withHall } from "./notes-answers.mjs";
import { scaled } from "./timing.mjs";
import { topicsAnswers } from "./topics-answers.mjs";
import { journeyServer } from "./vite-server.mjs";

const require = createRequire(import.meta.url);
const axe = readFileSync(require.resolve("axe-core/axe.min.js"), "utf8");
// Each by its full name: that is how a run on another Mac knows what to take along.
const pictures = process.env.HZ_CREW_PICTURES;
const only = process.env.HZ_CREW_ONLY;
const onlyWalk = process.env.HZ_CREW_WALK;
const onlyMode = process.env.HZ_CREW_MODE;
if (pictures) mkdirSync(pictures, { recursive: true });
const SIZES = { 390: [390, 844], 820: [820, 1180] };

async function opened(browser, { width, mode, engine }, state, at, part = "") {
  const [w, height] = SIZES[width];
  const context = await browser.newContext({
    viewport: { width: w, height },
    colorScheme: mode,
    deviceScaleFactor: 2,
    hasTouch: true,
    ...(engine === "chromium" ? { isMobile: true } : {}),
  });
  const page = await context.newPage();
  const errors = [];
  page.on("pageerror", (error) => errors.push(String(error)));
  const hz = crewAnswers(state);
  const kept = notesAnswers({ nothing: "nothing", one: "few", many: "many" }[state]);
  Object.assign(hz.answers, kept.answers);
  hz.notes = kept.now;
  const talks = topicsAnswers(state);
  Object.assign(hz.answers, talks.answers);
  hz.topics = talks.now;
  const { "/api/heinzel/topic-follow": follow, ...told } = netAnswers(state);
  Object.assign(hz.answers, told, part && { "/api/heinzel/topic-follow": follow });
  await page.route(
    (url) => url.pathname.startsWith("/api/"),
    async (route) => {
      const url = new URL(route.request().url());
      hz.now.asked.push(url.pathname);
      if (/\/heinzel\/latest-/.test(url.pathname))
        return url.pathname.endsWith("/latest-scheduled-agent-proposal")
          ? await route.fulfill({ status: 404, json: { error: "There is no proposal." } })
          : await route.fulfill({ json: null });
      const body = await hz.answers[url.pathname]?.(route.request().postDataJSON(), url.searchParams);
      if (!body) return await route.fulfill({ status: 404, json: { error: `no answer for ${url.pathname}` } });
      await route.fulfill({ status: Number.isInteger(body.status) ? body.status : 200, json: body });
    },
  );
  await page.goto(`${base}/e2e/crew.html?mode=${mode}&at=${encodeURIComponent(at)}${part && `&part=${part}`}`);
  const settled = () =>
    page.evaluate(() =>
      Promise.all(
        document
          .getAnimations()
          .filter((one) => Number.isFinite(one.effect?.getComputedTiming().endTime))
          .map((one) => one.finished.catch(() => 0)),
      ),
    );
  const picture = async (name) => {
    await settled();
    if (pictures) await page.screenshot({ path: `${pictures}/${name}-${width}-${mode}-${engine}.png` });
  };
  /** Names, contrast, nothing wider than the screen, and targets for a finger. */
  const sound = async (name, selector) => {
    await settled();
    await page.evaluate(axe);
    const violations = await page.evaluate(async (selector) => {
      const found = await window.axe.run(document.querySelector(selector), {
        runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"] },
      });
      return found.violations.map((one) => `${one.id}: ${one.nodes.map((n) => n.target.join(" ")).join("; ")}`);
    }, selector);
    assert.deepEqual(violations, [], `axe on ${name}`);
    const wrong = await page.locator(selector).evaluateAll((boxes) =>
      boxes.flatMap((box) => {
        const small = [...box.querySelectorAll("button, summary, a[data-pane-action]")]
          // A switch has 44 px around it, and a dot of a net takes every press within 28 px of it.
          .filter((b) => b.getAttribute("role") !== "switch" && !("netDot" in b.dataset))
          .filter((b) => b.checkVisibility() && b.getBoundingClientRect().height < 43.5)
          .map((b) => `small: ${b.textContent || b.ariaLabel}`);
        const right = box.getBoundingClientRect().right + 0.5;
        const wide = [...box.querySelectorAll("*")]
          .filter(
            (e) =>
              e.checkVisibility() && !e.closest(".sr-only, .react-flow") && e.getBoundingClientRect().right > right,
          )
          .map((e) => `wide: ${e.textContent}`);
        return [...small, ...wide];
      }),
    );
    assert.deepEqual(wrong, [], `sizes on ${name}`);
  };
  const field = page.locator(".chat-panel-composer textarea");
  return { page, context, hz, errors, picture, sound, field };
}

const TALK = "[data-crew-talk]";
const FOOT = "[data-chat-foot]";

/** Helmi's chat with nothing in it, one message with its answer, and many. */
async function talk(browser, options) {
  for (const state of ["nothing", "one", "many"]) {
    const { page, context, errors, picture, sound, field } = await opened(browser, options, state, `/?chat=${helmi}`);
    await field.waitFor({ timeout: scaled(60_000) });
    if (state === "nothing") {
      await page.waitForTimeout(500);
      assert.equal(await page.locator(TALK).count(), 0);
    } else {
      await page.getByText("I get up at 6 tomorrow. Please come earlier.").waitFor();
      // Nobody can take it for something the person wrote.
      assert.equal(await page.locator('[data-message-speaker="you"]').getByText("Please come earlier").count(), 0);
      await sound(`the talk with ${state}`, TALK);
    }
    // The lines come a moment after the conversation: its end stays in sight.
    if (state === "many") await page.getByText("birch is not there now. I'll tell you").waitFor();
    const hidden = await page.evaluate(() => {
      const list = document.querySelector("[data-newest]").parentElement;
      return list.scrollHeight - list.clientHeight - list.scrollTop;
    });
    assert.ok(hidden < 30, `the end of the talk stays in sight, ${hidden} pixels are below`);
    await picture(`talk-${state}`);
    if (state === "many") {
      const line = page.getByRole("button", { name: /^Nele, Bruno and Ida · 4 messages/ });
      await line.click();
      await page.getByText("Eight glasses yesterday").waitFor();
      await line.scrollIntoViewIfNeeded();
      await picture("talk-many-open");
      await sound("an open line", TALK);
      await page.getByText("Birch is not there now; it goes there when it is back.").waitFor();
      await page.getByRole("button", { name: "Open the chat with Bruno" }).last().click();
      await page.waitForFunction(() => window.hzPlace().includes("5FAX"));
    }
    assert.deepEqual(errors, []);
    await context.close();
  }
}

/** Nele's chat: others began these turns, and one message waits to be read. */
async function woken(browser, options) {
  const { page, context, errors, picture, sound, field } = await opened(browser, options, "many", `/?chat=${nele}`);
  await field.waitFor({ timeout: scaled(60_000) });
  await page.getByText("Tomorrow I come at 21:30, because you get up at 6.").waitFor();
  await page.getByText("Do you have the list of plants").waitFor();
  assert.equal(await page.getByText("Message from Helmi, ").count(), 0, "the message says it itself");
  assert.equal(await page.getByText("I get up at 6 tomorrow. Please come earlier.").count(), 1, "and only once");
  await page.getByText("on birch", { exact: true }).waitFor();
  // What was asked stands above its answer, and that above the report.
  const all = await page.evaluate(() => document.querySelector("[data-newest]").parentElement.textContent);
  const places = [
    "I get up at 6 tomorrow. Please come",
    "Done. I say good night at 21:30",
    "Tomorrow I come at 21:30",
    "How are you doing?",
    "I'm well. Good night went out",
    "Helmi asked how I am",
  ].map((words) => all.indexOf(words));
  assert.ok(
    places.every((place, index) => place > (places[index - 1] ?? -1)),
    `in their order: ${places}`,
  );
  await picture("woken-end");
  await sound("a woken chat", TALK);
  await page.getByText("Say good night at 22:30, please.").scrollIntoViewIfNeeded();
  await picture("woken-top");
  assert.deepEqual(errors, []);
  await context.close();
}

/** A question to all while the answer is written: one line that keeps its height while the others answer. */
async function live(browser, options) {
  const { page, context, hz, errors, picture, field } = await opened(browser, options, "one", `/?chat=${helmi}`);
  await field.waitFor({ timeout: scaled(60_000) });
  const talk = hz.now.talks[helmi];
  const asks = { ...hz.row("user", "Ask them all how they are doing.", 4), status: "pending" };
  talk.rows = [...talk.rows, asks];
  hz.now.head = asks;
  const all = ["5FAW", "5FAX", "5FAY"].map((end) => hz.here(`hz-01ARZ3NDEKTSV4RRFFQ69G${end}`));
  talk.messages = [...talk.messages, hz.written(hz.here(helmi), all, "How are you doing?", 2, { over: false })];
  await page.reload();
  const line = page.locator(TALK).last();
  await line.getByText(/^Told Nele, Bruno and Ida: How are you doing/).waitFor();
  await picture("live-1");
  const tall = (await line.boundingBox()).height;
  talk.messages = [
    ...talk.messages,
    hz.written(all[1], [hz.here(helmi)], "Fine! Eight glasses yesterday.", 0.5, { over: false }),
  ];
  await line.getByText("Nele, Bruno and Ida · 2 messages").waitFor();
  assert.equal((await line.boundingBox()).height, tall, "its height stays");
  await picture("live-2");
  hz.now.head = null;
  talk.rows = [...talk.rows.slice(0, -1), { ...asks, status: "completed" }, hz.row("assistant", "All are well.", 0)];
  await page.getByText("All are well.").waitFor();
  await picture("live-3");
  assert.deepEqual(errors, []);
  await context.close();
}

/** What runs: nothing, one thing, several; opened, stopped, and gone. */
async function works(browser, options) {
  const { page, context, hz, errors, picture, sound, field } = await opened(
    browser,
    options,
    "many",
    `/?chat=${helmi}`,
  );
  await field.waitFor({ timeout: scaled(60_000) });
  await page.getByRole("button", { name: "Helmi is running 3 things" }).waitFor();
  await picture("works-3");
  await sound("the line", FOOT);
  await page.getByRole("button", { name: "Helmi is running 3 things" }).click();
  await page.getByText("412 Garden/tea.md").waitFor();
  await picture("works-3-open");
  await sound("the open line", FOOT);
  await page.getByRole("button", { name: "Stop: Look for tea in the notes" }).click();
  await page.getByText("Stopping …").waitFor();
  await picture("works-stopping");
  await page.getByText("was stopped, after 3 min").waitFor();
  await picture("works-stopped");
  await page.getByRole("button", { name: "Helmi is running 2 things" }).click();
  hz.now.commands = COMMANDS.one;
  await page.getByText("Running: Count the words in all notes").waitFor();
  await picture("works-1");
  await sound("one thing", FOOT);
  await page.getByRole("button", { name: "Stop: Count the words in all notes" }).click();
  await page.locator('[aria-label="What Helmi has going on"]').waitFor({ state: "detached" });
  // Where Heinzels run nothing, nothing is said and nothing is asked again.
  hz.now.able = false;
  hz.now.commands = COMMANDS.many;
  await page.reload();
  await field.waitFor();
  await page.waitForTimeout(2500);
  assert.equal(await page.getByText("things").count(), 0);
  assert.ok(hz.now.asked.length > 0 && ago(0));
  assert.deepEqual(errors, []);
  await context.close();
}

/** Helpers in the same line: alone, beside a command, opened, stopped, and only one left. */
async function helpers(browser, options) {
  const { page, context, hz, errors, picture, sound, field } = await opened(
    browser,
    options,
    "nothing",
    `/?chat=${helmi}`,
  );
  hz.now.commands = COMMANDS.helpers;
  await page.reload();
  await field.waitFor({ timeout: scaled(60_000) });
  await page.getByRole("button", { name: "Helmi has 3 sub-Heinzels at work" }).waitFor();
  await picture("helpers-3");
  hz.now.commands = [...COMMANDS.helpers, ...COMMANDS.one];
  const line = page.getByRole("button", { name: "3 sub-Heinzels and 1 command at work" });
  await line.click();
  await page.getByText("Searching the web").waitFor();
  await picture("helpers-mixed-open");
  await sound("helpers", FOOT);
  await page.getByRole("button", { name: "Stop: Find out what a Heinzelmännchen is" }).click();
  await page.getByText("A small helpful spirit from Cologne").waitFor();
  await picture("helpers-found");
  await page.getByRole("button", { name: "2 sub-Heinzels and 1 command at work" }).click();
  await page.getByText("A small helpful spirit from Cologne").waitFor({ state: "detached" });
  hz.now.commands = COMMANDS.helpers.slice(0, 1);
  await page.getByText("Sub-Heinzel at work: Look up when").waitFor();
  await picture("helpers-1");
  assert.deepEqual(errors, []);
  await context.close();
}

/** The checklist: none, one, many; opened, ticked, added to, struck out, and an hz without it. */
async function checklist(browser, options) {
  const { page, context, hz, errors, picture, sound, field } = await opened(browser, options, "one", `/?chat=${helmi}`);
  const list = page.getByRole("list", { name: "What Helmi has to do" });
  const again = async (items) => {
    hz.now.todo = items;
    await page.reload();
    await field.waitFor({ timeout: scaled(60_000) });
  };
  await again(TODO.one);
  await page.getByRole("button", { name: "0 of 1 done: Pack the books" }).waitFor();
  await picture("todo-1");
  await again(TODO.many);
  const line = page.getByRole("button", { name: "Waiting for you: Choose the day" });
  await line.click();
  assert.match(await list.locator("li").first().textContent(), /Choose the day.*which day suits you/);
  await picture("todo-many-open");
  await sound("the checklist", FOOT);
  await page.getByRole("checkbox", { name: /Choose the day/ }).click();
  await page.getByRole("button", { name: "2 of 6 done: Pack the books" }).waitFor();
  assert.match(await list.locator("li").first().textContent(), /Choose the day/, "a ticked row stays under the finger");
  await page.getByRole("textbox", { name: "Something for Helmi to do" }).fill("Tell the neighbours");
  await page.keyboard.press("Enter");
  await list.getByText("Tell the neighbours").waitFor();
  assert.equal(await page.getByRole("textbox", { name: "Something for Helmi to do" }).inputValue(), "");
  await page.getByRole("button", { name: "Remove: Buy tape" }).focus();
  await page.keyboard.press("Enter");
  await list.getByText("Buy tape").waitFor({ state: "detached" });
  await page.waitForFunction(() => document.activeElement?.hasAttribute("data-todo-strike"));
  await picture("todo-changed");
  await again(null);
  await page.waitForTimeout(800);
  assert.equal(await page.getByRole("region", { name: "What Helmi has to do" }).count(), 0);
  assert.deepEqual(errors, []);
  await context.close();
}

const MAIN = "main";

/** The notes: none, a few, 300; found, opened, written, changed, deleted and back. */
async function notes(browser, options) {
  for (const state of ["nothing", "many", "one"]) {
    const { page, context, hz, errors, picture, sound } = await opened(browser, options, state, "/heinzel/notes");
    const button = (name) => page.getByRole("button", { name, exact: true });
    const search = page.getByRole("searchbox", { name: "Search the notes" });
    await search.waitFor({ timeout: scaled(60_000) });
    if (state === "nothing") await page.getByText("Nothing is written down yet.").waitFor();
    else await page.getByText(state === "many" ? "300 notes" : "5 notes", { exact: true }).waitFor();
    const noNotes = page.getByText(/called like the lists hz keeps.*: larch\/Trips\/index\.md$/);
    assert.equal(await noNotes.count(), state === "nothing" ? 0 : 1, "a file by hand that is no note is named");
    await picture(`notes-${state}`);
    await sound(`the notes with ${state}`, MAIN);
    if (state === "one") {
      await search.fill("heating");
      await page.getByText("1 note", { exact: true }).waitFor();
      await search.fill("");
      const tag = (name) => page.getByRole("radio", { name });
      assert.ok(await tag("Any tag").isChecked());
      await page.locator("label", { hasText: "#home" }).click();
      await page.getByText("2 notes", { exact: true }).waitFor();
      assert.ok(await tag(/^#home/).isChecked());
      await picture("notes-one-tag");
      await page.locator("label", { hasText: "Any tag" }).click();
      await page.getByText("The tag “singing” is “choir” now.").waitFor();
      await button("Undo").click();
      await page.getByText("The tag “singing” is “choir” now.").waitFor({ state: "detached" });
      await page.getByRole("button", { name: /^Choir/ }).click();
      await page.getByRole("heading", { name: "Choir" }).last().waitFor();
      await page.getByText("not written yet").waitFor();
      await picture("note");
      await sound("a note", MAIN);
      await page.getByRole("link", { name: "Nele" }).click();
      await page.getByText("My sister.").waitFor();
      assert.match(await page.evaluate(() => window.hzPlace()), /heinzel\/note\/n-0000000002/);
      await button("Edit").click();
      await page.getByRole("textbox", { name: "Text" }).fill("My sister. Her birthday is on 4 May.");
      await picture("note-edit");
      await sound("the editor", MAIN);
      hz.notes.conflict = true;
      await button("Save").click();
      await page.getByText("Nele has changed this note meanwhile.").waitFor();
      assert.equal(
        await page.getByRole("textbox", { name: "Text" }).inputValue(),
        "My sister. Her birthday is on 4 May.",
      );
      hz.notes.conflict = false;
      await button("Save").click();
      await page.getByText("Her birthday is on 4 May.").waitFor();
      await button("Delete").click();
      await page.getByText("This note is in the trash.").waitFor();
      await picture("note-deleted");
      await button("Bring back").click();
      await button("Delete").click();
      await page.getByText("This note is in the trash.").waitFor();
      await button("All notes").click();
      await page.getByText("4 notes", { exact: true }).waitFor();
      await button("Trash").click();
      await page.getByRole("button", { name: "Back to the notes" }).waitFor();
      assert.equal(await page.getByRole("button", { name: /^Delete for good/ }).count(), 0, "only the trash itself");
      await button("Delete for good: Nele").click();
      await page.getByRole("alertdialog").waitFor();
      await picture("notes-drop");
      await page.getByRole("alertdialog").getByRole("button", { name: "Delete for good" }).click();
      await page.getByText("The trash is empty.").waitFor();
      await button("Back to the notes").click();
      await page.getByRole("button", { name: /^Letter from the landlord/ }).click();
      await page.getByText("May hold somebody else's words.").waitFor();
      await picture("note-strangers");
      await button("It is fine").click();
      await page.getByText("May hold somebody else's words.").waitFor({ state: "detached" });
      await button("All notes").click();
      await button("New note").click();
      await page.getByRole("textbox", { name: "Title" }).fill("Tea");
      await page.getByRole("textbox", { name: "Text" }).fill("Green, not too hot.");
      withHall(hz.notes); // the list is asked for again once this one is saved
      await button("Save").click();
      await page.getByText("Green, not too hot.").waitFor();
      await page.getByText("Choir", { exact: true }).last().waitFor();
      await button("All notes").click();
      await page.getByRole("button", { name: /^Where the choir sang/ }).click();
      await page.getByText("This doesn't hold any longer.").waitFor();
      await picture("note-retired");
      await button("Now there is Where the choir sings").click();
      await page.getByText("it was meant to hold until 1 November 2026").waitFor();
      await page.getByRole("link", { name: "The plan of the town" }).waitFor();
      await picture("note-standing");
      await sound("a note that says how far it holds", MAIN);
      await button("It is right").click();
      await page.getByText("Confirmed: You").waitFor();
      assert.equal(await button("It is right").count(), 0);
    }
    assert.deepEqual(errors, []);
    await context.close();
  }
}

/** The shared files: who changed what, and one brought back. */
async function files(browser, options) {
  const { page, context, hz, errors, picture, sound } = await opened(browser, options, "one", "/heinzel/notes");
  await page.getByRole("radio", { name: "Files" }).click({ timeout: scaled(60_000) });
  await page.getByText("removed by Bruno, Nele").waitFor();
  await picture("files");
  await sound("the files", MAIN);
  await page.getByRole("button", { name: /^Bring back Balcony\/plan.md/ }).click();
  await page.getByText("Balcony/plan.md is back as it was.").waitFor();
  await picture("files-back");
  hz.now.able = false;
  await page.reload();
  await page.getByRole("searchbox", { name: "Search the notes" }).waitFor();
  await page.waitForTimeout(500);
  assert.equal(await page.getByRole("radio", { name: "Files" }).count(), 0);
  assert.deepEqual(errors, []);
  await context.close();
}

/** Topics: the list, one talk, following, the person's own words, a lost answer, and an older talk. */
async function topics(browser, options) {
  for (const state of ["nothing", "one", "many"]) {
    const { page, context, hz, errors, picture, sound } = await opened(browser, options, state, "/heinzel/topics");
    const button = (name) => page.getByRole("button", { name, exact: true });
    if (state === "nothing") {
      await page.getByText("There is no topic yet.").waitFor({ timeout: scaled(60_000) });
      await picture("topics-nothing");
      await context.close();
      continue;
    }
    await page.getByText("Bruno and Ada follow it").waitFor({ timeout: scaled(60_000) });
    await page.getByText("You follow it").waitFor();
    await page.getByText("Nobody follows it yet").waitFor();
    await picture("topics");
    await sound("the topics", MAIN);
    await page.getByRole("button", { name: /^#choir/ }).click();
    await page.getByText("On Tuesday I come later, at half past eight.").waitFor();
    assert.match(await page.evaluate(() => window.hzPlace()), /heinzel\/topic\/choir/);
    await picture(`topic-${state}`);
    await sound(`a topic with ${state}`, MAIN);
    if (state === "many") {
      await page.getByRole("button", { name: "Show older ones" }).click();
      await page.getByText("Practice number 50 went well.").waitFor();
    } else {
      await page.getByRole("button", { name: "Bruno and Ada follow it" }).click();
      await page.getByRole("switch", { name: "You" }).click();
      await page.getByRole("switch", { name: "Nele" }).click();
      await page.getByRole("checkbox").first().waitFor();
      await page.getByRole("button", { name: "You, Nele, Bruno and Ada follow it" }).waitFor();
      await picture("topic-followers");
      await sound("who follows", MAIN);
      const field = page.getByRole("textbox", { name: "Write to #choir" });
      await field.fill("Shall I bring cake?");
      hz.topics.lose = true;
      await button("Send").click();
      await page.getByText("The answer was lost.").waitFor();
      assert.equal(await field.inputValue(), "Shall I bring cake?");
      await button("Send").click();
      await page.waitForFunction(() => !document.querySelector("textarea").value);
      assert.equal(hz.topics.talk.filter(({ text }) => text === "Shall I bring cake?").length, 1, "written once");
      await page.getByRole("searchbox", { name: "Search what was said" }).fill("tea");
      await page.getByText("On Tuesday I come later").waitFor({ state: "detached" });
      await button("1 note").click();
      await page.getByRole("searchbox", { name: "Search the notes" }).waitFor();
    }
    assert.deepEqual(errors, []);
    await context.close();
  }
}

/** The notes as a net: a dot opens its note, a tag lights its notes up, the arrow keys go from dot to dot. */
async function net(browser, options) {
  for (const state of ["one", "many"]) {
    const { page, context, errors, picture, sound } = await opened(browser, options, state, "/heinzel/notes");
    await page.getByRole("radio", { name: "Picture" }).click({ timeout: scaled(60_000) });
    const dots = page.locator("[data-net-dot]");
    await dots.first().waitFor();
    assert.equal(await dots.count(), state === "many" ? 300 : 5, "the notes, and no Heinzel's page");
    await page.waitForTimeout(300);
    const places = () => dots.evaluateAll((all) => all.map((one) => JSON.stringify(one.getBoundingClientRect())));
    const before = await places();
    await picture(`net-${state}`);
    await sound(`the net with ${state}`, MAIN);
    assert.deepEqual(await places(), before, "nothing moves by itself");
    if (state === "many") await page.getByText("12 notes with fewer links are only in the list.").waitFor();
    await page
      .locator("label", { hasText: state === "many" ? /^#tag-3 / : /^#home/ })
      .first()
      .click();
    await page.waitForTimeout(300);
    await picture(`net-${state}-tag`);
    await page.locator('[data-net-dot][tabindex="0"]').focus();
    const first = await page.evaluate(() => document.activeElement.dataset.netDot);
    for (const key of ["ArrowRight", "ArrowDown", "ArrowLeft", "ArrowUp"]) await page.keyboard.press(key);
    await page.keyboard.press("ArrowRight");
    assert.ok(first && (await page.evaluate(() => document.activeElement.dataset.netDot)), "a dot keeps the focus");
    if (state === "one") {
      const boat = page.getByRole("button", { name: "Boat", exact: true });
      await page.locator(".react-flow").scrollIntoViewIfNeeded();
      const box = await boat.boundingBox();
      // Beside the dot, as a finger lands.
      await page.mouse.click(box.x + box.width / 2 + 18, box.y + box.height / 2);
    } else await page.keyboard.press("Enter");
    await page.getByRole("button", { name: "All notes" }).waitFor();
    if (state === "one") await page.getByText("The boat is at the lake").waitFor();
    assert.deepEqual(errors, []);
    await context.close();
  }
}

/** The tab "Crew": list and picture, a line read, one moved into the middle, its topics; beside a chat; and everybody's. */
async function crew(browser, options) {
  for (const state of ["nothing", "one", "many"]) {
    const { page, context, errors, picture, sound } = await opened(browser, options, state, "/", "page");
    const button = (name) => page.getByRole("button", { name, exact: true });
    if (state === "nothing") {
      await page.getByText("Helmi has not talked with another Heinzel").waitFor({ timeout: scaled(60_000) });
      await page.getByText("Helmi follows no topic yet.").waitFor();
      await picture("crew-nothing");
      await context.close();
      continue;
    }
    await page
      .getByRole("button", { name: /^Nele/ })
      .first()
      .waitFor({ timeout: scaled(60_000) });
    await picture(`crew-list-${state}`);
    await sound(`who it talks with, ${state}`, MAIN);
    if (state === "one") {
      await page.getByRole("button", { name: /^Nele/ }).first().click();
      await page.getByText("Can you sing on Tuesday?").waitFor();
      await picture("crew-talk");
      await page.getByRole("button", { name: /^Nele/ }).first().click();
      await button("Stop following #choir").click();
      await page.getByText("Helmi follows no topic yet.").waitFor();
      await page.getByRole("textbox", { name: "Topic to follow" }).fill("#garden");
      await button("Follow").click();
      await button("Stop following #garden").waitFor();
    }
    await page.getByRole("radio", { name: "Picture" }).click();
    await page.locator("[data-net-dot]").first().waitFor();
    await page.waitForTimeout(300);
    await picture(`crew-net-${state}`);
    await sound(`the picture, ${state}`, MAIN);
    if (state === "one") {
      const line = await page
        .locator(".react-flow__edge")
        .filter({ has: page.locator("path") })
        .first()
        .boundingBox();
      await page.mouse.click(line.x + line.width / 2, line.y + line.height / 2);
      await button("Close").waitFor();
      assert.ok(
        await button("Close").evaluate((one) => one.getBoundingClientRect().top < innerHeight - 40),
        "in sight",
      );
      const top = () => page.locator(".react-flow").evaluate((one) => one.getBoundingClientRect().top + scrollY);
      const stood = await top();
      await picture("crew-net-talk");
      await page
        .locator("[data-net-dot]")
        .filter({ has: page.locator("*") })
        .and(page.getByRole("button", { name: /^Nele,/ }))
        .focus();
      await page.keyboard.press("Enter");
      await page.getByText("In the middle: Nele").waitFor();
      assert.equal(await top(), stood, "the picture stays where it is");
      // A press right on a dot is the dot's, although its lines end there.
      await button("Back to Helmi").click();
      await page.waitForTimeout(300);
      await page.locator('[data-net-dot][aria-label^="Nele,"]').click();
      await page.getByText("In the middle: Nele").waitFor();
      await page.waitForTimeout(300);
      await picture("crew-net-moved");
      await button("Back to Helmi").click();
      await page.getByText("In the middle: Nele").waitFor({ state: "detached" });
      await page.getByRole("radio", { name: "All time" }).click();
      await page.getByText("What two Heinzels on another Mac").waitFor();
    }
    assert.deepEqual(errors, []);
    await context.close();
  }
  const beside = await opened(browser, options, "many", "/", "beside");
  await beside.page.getByRole("button", { name: /^Nele/ }).first().waitFor();
  await beside.picture("crew-beside");
  await beside.sound("the tab beside a chat", MAIN);
  await beside.page.getByRole("radio", { name: "Picture" }).click();
  await beside.page.locator("[data-net-dot]").first().waitFor();
  await beside.page.waitForTimeout(300);
  await beside.picture("crew-beside-net");
  assert.deepEqual(beside.errors, []);
  await beside.context.close();
  const all = await opened(browser, options, "many", "/heinzel");
  const heading = all.page.getByRole("heading", { name: "Who talks with whom" });
  await heading.waitFor({ timeout: scaled(60_000) });
  await heading.scrollIntoViewIfNeeded();
  await all.page.getByRole("radio", { name: "Picture" }).click();
  await all.page.locator("[data-net-dot]").first().waitFor();
  await all.page.waitForTimeout(300);
  await all.page.locator(".react-flow").scrollIntoViewIfNeeded();
  await all.picture("crew-everybody");
  await all.sound("everybody's picture", MAIN);
  assert.deepEqual(all.errors, []);
  await all.context.close();
}

const vite = await journeyServer("crew");
await vite.listen();
const base = vite.resolvedUrls.local[0].replace(/\/$/, "");
const outcomes = [];
const faults = []; // every one is told, so that one run shows them all
try {
  for (const [engine, launcher] of Object.entries({ chromium, webkit })) {
    const widths = Object.keys(SIZES)
      .map(Number)
      .filter((width) => !only || only.split(",").includes(`${engine}-${width}`));
    if (widths.length === 0) continue;
    const browser = await launcher.launch();
    try {
      for (const width of widths)
        for (const mode of ["light", "dark"].filter((each) => !onlyMode || each === onlyMode))
          for (const walk of [talk, woken, live, works, helpers, checklist, notes, files, topics, net, crew].filter(
            ({ name }) => !onlyWalk || onlyWalk.split(",").includes(name),
          )) {
            const where = `${walk.name} ${engine} ${width} ${mode}`;
            try {
              await walk(browser, { width, mode, engine });
              outcomes.push(where);
            } catch (error) {
              const page = browser.contexts().at(-1)?.pages().at(-1);
              if (pictures) await page?.screenshot({ path: `${pictures}/failed-${where.replaceAll(" ", "-")}.png` });
              const stood = await page?.evaluate(() => document.body.textContent.slice(0, 1500));
              console.error(`${where} stood at: ${stood}\n${error.stack}`);
              faults.push(where);
              await Promise.all(browser.contexts().map((context) => context.close()));
            }
          }
    } finally {
      await browser.close();
    }
  }
  assert.deepEqual(faults, []);
  console.log(JSON.stringify(outcomes));
} finally {
  await vite.close();
}
