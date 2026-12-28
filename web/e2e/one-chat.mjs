// One kind of chat (ADR 0157, bead agqz) against a real isolated `hz ui`: the first start names the first Heinzel, its
// chat opens with the face, the name and its switcher, the side panel and Close; there is no general chat and no "Back to chat".
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { chromium } from "playwright-core";
import { chooseFirst, findingsHaveStood, openAppWithSetupClosed, openInside, toChat, toPage } from "./chat-ready.mjs";

const require = createRequire(import.meta.url);
const url = new URL(process.argv[2] ?? "");
const token = /(?:^#|&)token=([^&]+)/.exec(url.hash)?.[1] ?? "";
url.pathname = "/doctor";
const browser = await chromium.launch({ headless: true });
const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
const axe = readFileSync(require.resolve("axe-core/axe.min.js"), "utf8");
const errors = [];
page.on("pageerror", (error) => errors.push(String(error)));

async function accessible(selector) {
  await page.evaluate(axe);
  const violations = await page.evaluate(async (selector) => {
    const found = await window.axe.run(document.querySelector(selector), {
      runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"] },
    });
    return found.violations.map(
      (violation) => `${violation.id}: ${violation.help} ${violation.nodes.map((n) => n.target.join(" ")).join("; ")}`,
    );
  }, selector);
  assert.deepEqual(violations, [], `axe in ${selector}`);
}

// Today keeps quiet about what hz found less than a minute ago. The walk needs a card to ask about, however fast it is.
await page.route("**/api/system/doctor", async (route) => {
  const response = await route.fetch();
  const report = await response.json();
  const headline = { ...report.headline, title: "Two things to look at", detail: "", fresh: false, calm: false };
  await route.fulfill({ response, json: { ...report, status: "degraded", headline } });
});

try {
  await findingsHaveStood(page); // Today's card with "Ask Helmi"
  // Setup closes only after the profile answered and the splash left (chat-ready.mjs); a known person starts it.
  await openAppWithSetupClosed(page, url);
  const chat = page.getByRole("complementary", { name: "Chat" });
  // Nothing to choose first: a message box. Who wants to choose presses the quiet button under it.
  await chat.getByRole("textbox", { name: "What should Helmi do for you?" }).waitFor({ timeout: 60_000 });
  await accessible('[aria-label="Chat"] form');
  await chooseFirst(page).click();
  await chat.getByRole("heading", { name: "Meet your first Heinzelmännchen" }).waitFor({ timeout: 60_000 });
  await accessible('[aria-label="Chat"] form');
  // The look editor in a real browser: the hat overlay lies inside the figure, arrow keys pick a hat, Surprise me
  // changes the figure, Undo brings it back, and the form passes axe at the phone and the desktop size.
  const figure = chat.locator("svg[role=img]").first();
  const hatPart = chat.getByRole("radio", { name: "Change the hat" });
  const box = await figure.boundingBox();
  const spot = await hatPart.boundingBox();
  assert.ok(box && spot && spot.height > 8 && spot.width > 8, "the hat overlay has a size");
  assert.ok(
    spot.x >= box.x - 1 &&
      spot.y >= box.y - 1 &&
      spot.x + spot.width <= box.x + box.width + 1 &&
      spot.y + spot.height <= box.y + box.height + 1,
    `the hat overlay lies inside the figure: ${JSON.stringify({ box, spot })}`,
  );
  await hatPart.focus();
  await page.keyboard.press("Enter");
  assert.equal(await hatPart.getAttribute("aria-checked"), "true", "the hat part is chosen");
  const before = await figure.evaluate((node) => node.outerHTML);
  // The kinds of hat are a group of their own above them.
  const hats = chat.getByRole("radiogroup", { name: "Hat", exact: true }).locator('button[role="radio"]');
  // The swatches are one radio group: one tab stop, arrow keys choose; Space chooses the focused swatch.
  await hats.nth(2).focus();
  await page.keyboard.press("Space");
  await hats.and(chat.getByRole("radio", { checked: true })).waitFor();
  assert.notEqual(await figure.evaluate((node) => node.outerHTML), before, "a hat colour changes the figure");
  const undo = chat.getByRole("button", { name: "Undo" });
  const beforeSurprise = await figure.evaluate((node) => node.outerHTML);
  await chat.getByRole("button", { name: "Surprise me" }).click();
  assert.notEqual(await figure.evaluate((node) => node.outerHTML), beforeSurprise, "Surprise me changes the figure");
  assert.equal(await undo.isDisabled(), false, "Undo is enabled after Surprise me");
  await undo.click();
  assert.equal(await figure.evaluate((node) => node.outerHTML), beforeSurprise, "Undo brings the look back");
  await page.setViewportSize({ width: 375, height: 812 });
  await accessible('[aria-label="Chat"] form');
  await page.setViewportSize({ width: 1440, height: 900 });
  await accessible('[aria-label="Chat"] form');
  await chat.getByLabel("What do you call it?").fill("Helmi");
  await chat.getByRole("button", { name: "Start" }).click();

  const face = chat.getByRole("button", { name: /^Helmi.*\. Switch Heinzel$/ });
  await face.waitFor({ timeout: 60_000 });
  await chat.getByLabel("Message Helmi").waitFor();
  assert.equal(await page.getByText("Back to chat", { exact: true }).count(), 0, "no Back to chat");
  await accessible('[aria-label="Chat"] .chat-panel-header');

  // The state is computed by the backend; this fixture patches the list the browser gets (the profile's own hz, not
  // the live one) so a waiting Heinzel shows its word and pose in the header and the switcher.
  await page.route("**/heinzel/sessions*", async (route) => {
    const response = await route.fetch();
    const body = await response.json();
    for (const session of body.sessions ?? []) session.activity = "waiting_for_you";
    await route.fulfill({ response, json: body });
  });
  await face.click();
  const list = page.getByRole("dialog", { name: "Your Heinzels" });
  await list.getByRole("button", { name: /Helmi/ }).waitFor();
  await list.getByText("Waiting for you").waitFor();
  assert.equal(await list.locator('svg[data-state="waiting"]').count(), 1, "the row shows the waiting pose");
  await face.getByText("Waits for your yes").waitFor();
  assert.equal(await face.locator('svg[data-state="waiting"]').count(), 1, "the header shows the waiting pose");
  await accessible('[role="dialog"]');
  await accessible('[aria-label="Chat"] .chat-panel-header');
  await page.unroute("**/heinzel/sessions*");
  await list.getByRole("button", { name: "New Heinzel" }).waitFor();
  await page.keyboard.press("Escape");
  assert.ok(await face.evaluate((node) => node === document.activeElement), "focus returns to the name");

  const look = chat.getByRole("button", { name: "Look inside", exact: true });
  await look.click();
  const inside = chat.getByRole("complementary", { name: "Inside Helmi" });
  assert.equal(await inside.getByRole("button", { name: "Earlier chats" }).count(), 0, "no earlier general chats");
  await inside.getByRole("button", { name: "Search this chat" }).click();
  const search = chat.getByRole("search", { name: "Search Heinzel chats" });
  await search.waitFor();
  // One field with a scope choice; Escape closes it and focus returns to the panel's button.
  assert.ok(
    await search.getByLabel("Search messages").evaluate((node) => node === document.activeElement),
    "field focus",
  );
  await search.getByRole("radio", { name: "All Heinzels" }).waitFor({ state: "attached" });
  await page.keyboard.press("Escape");
  await search.waitFor({ state: "detached" });
  assert.ok(await look.evaluate((node) => node === document.activeElement), "focus returns to the head after search");
  if (await inside.isVisible()) await look.click();

  // On a phone and in a narrow window the chat takes the whole height: its own bar is the first thing on the screen.
  // Its box grows with the text up to a third of the window, and what stands at the end of the text stays in view.
  const field = chat.getByLabel("Message Helmi");
  for (const [width, height] of [
    [375, 812],
    [900, 800],
  ]) {
    await page.setViewportSize({ width, height });
    await toChat(page);
    await page.waitForFunction(() => {
      const head = document.querySelector(".chat-panel-header")?.getBoundingClientRect();
      return head && head.top <= 2;
    });
    const tall = () => field.evaluate((node) => Math.round(node.getBoundingClientRect().height));
    const small = await tall();
    // Short ones: beside the model and the room's sign a phone's box has some 20 letters a line.
    await field.fill("One line.\n".repeat(6));
    const grown = await tall();
    assert.ok(grown > small * 2, `${width}: the box grows with six lines: ${small} to ${grown}`);
    assert.ok(await field.evaluate((node) => node.scrollHeight <= node.clientHeight), `${width}: nothing is cut`);
    await field.fill("One line of a longer letter to Helmi.\n".repeat(60));
    const most = await tall();
    assert.ok(most <= height / 3 + 1 && most > height / 4, `${width}: at most a third of ${height}: ${most}`);
    await field.fill("");
    assert.equal(await tall(), small, `${width}: an empty box is small again`);
  }

  // "Ask Helmi" on Today: a sentence on a line of its own, and one writes on below it, also when it is pressed again
  // while the chat is linked already. The hidden chat takes the cursor within the press, in its whole height.
  await page.setViewportSize({ width: 390, height: 844 });
  for (const said of ["What should I do first?", "And after that?"]) {
    await toPage(page);
    await page.getByRole("link", { name: "Today", exact: true }).first().click();
    await page.getByRole("button", { name: "Ask Helmi", exact: true }).first().click();
    await page.waitForFunction(() => document.activeElement?.matches(".chat-panel-composer textarea"));
    await page.keyboard.type(said);
    const asked = await field.evaluate((node) => ({
      last: node.value.split("\n").slice(-2),
      inView: node.scrollTop + node.clientHeight >= node.scrollHeight - 2,
    }));
    assert.match(asked.last[0], /^On my Today page /, `${said}: the text says where it is from`);
    assert.equal(asked.last[1], said, "typed on the line below it");
    assert.ok(asked.inView, "the line one writes on is in view");
    await page.waitForFunction(() => {
      const head = document.querySelector(".chat-panel-header").getBoundingClientRect();
      const box = document.querySelector(".chat-panel-composer").getBoundingClientRect();
      return head.top <= 2 && box.bottom <= innerHeight;
    });
  }
  await field.fill("");
  await page.setViewportSize({ width: 1440, height: 900 });

  // Without AI access the message goes in but is not answered: the line under the bubble says so and offers Try again.
  await chat.getByLabel("Message Helmi").fill("Good morning");
  await chat.getByRole("button", { name: "Send" }).click();
  const state = chat.locator('[data-message-state="not-answered"], [data-message-state="not-sent"]');
  await state.waitFor({ timeout: 60_000 });
  await state.getByRole("button", { name: "Try again" }).waitFor();
  assert.equal(await chat.getByRole("button", { name: "Retry the same message" }).count(), 0, "no composer retry");
  await accessible('[aria-label="Chat"] [data-message-state]');

  // Times on demand: a day heading, the time kept for screen readers, and the time shown by keyboard alone.
  await chat.getByRole("heading", { level: 3, name: "Today" }).waitFor();
  const row = chat.locator("[data-message-time-row]").last(); // the newest message is the one tab stop
  assert.match((await row.locator("time.sr-only").textContent()) ?? "", /\d{2}:\d{2}/, "the time is in the page");
  assert.equal(await chat.locator("[data-message-time]").count(), 0, "no time beside every message");
  await chat.getByLabel("Message Helmi").focus();
  assert.equal(await chat.locator('[data-message-time-row][tabindex="0"]').count(), 1, "one tab stop");
  let reached = false;
  // Shift+Tab one step at a time: the order of the presses is the point, so they cannot run together.
  for (let step = 0; step < 60 && !reached; step += 1) {
    await page.keyboard.press("Shift+Tab");
    reached = await row.evaluate((node) => node === document.activeElement);
  }
  assert.ok(reached, "the message is reachable by keyboard");
  await chat.locator("[data-message-time]").waitFor();
  assert.ok((await row.boundingBox())?.height >= 44, "the row is a 44 px target");
  // The row fades in; its colours are what they are once it stands.
  await row.evaluate((node) => Promise.all(node.getAnimations({ subtree: true }).map(({ finished }) => finished)));
  await accessible('[aria-label="Chat"] [data-message-time-row]');
  await page.keyboard.press("Escape");
  assert.equal(await chat.locator("[data-message-time]").count(), 0, "Escape hides the time");

  // Search finds the sent message in this chat and in all Heinzels; a result jumps to it, focused and highlighted.
  const openSearch = async () => {
    await openInside(page, "Search this chat");
    await search.waitFor();
  };
  await openSearch();
  await search.getByLabel("Search messages").fill("Good morning");
  await search.getByRole("button", { name: "Search", exact: true }).click();
  await search.getByRole("status").filter({ hasText: "1 result" }).waitFor({ timeout: 30_000 });
  await accessible('[role="search"]');
  await search.getByRole("radio", { name: "All Heinzels" }).check({ force: true });
  await search.getByLabel("Search messages").fill("Good morning");
  await search.getByRole("button", { name: "Search", exact: true }).click();
  const hit = search.getByRole("button", { name: /Helmi.*Good morning/ });
  await hit.waitFor({ timeout: 30_000 });
  const box44 = await hit.boundingBox();
  assert.ok(box44 && box44.height >= 44, "the result is a 44 px target");
  await hit.click();
  await search.waitFor({ state: "detached" });
  const jumped = chat.locator('[id^="message-"]', { hasText: "Search result" });
  await jumped.waitFor();
  assert.ok(await jumped.evaluate((node) => node === document.activeElement), "the jumped-to message has focus");
  assert.match(await jumped.textContent(), /Good morning/, "the highlighted message is the sent one");
  await accessible('[aria-label="Chat"]');

  // The default Heinzel survives a reload without a link, and on a phone the same header and menus pass axe.
  await page.setViewportSize({ width: 375, height: 812 });
  await page.goto(url.href);
  await page
    .getByRole("tab", { name: /Chat/ })
    .or(page.getByRole("button", { name: /^(Open the chat|Chat)$/ }))
    .first()
    .click();
  const phoneFace = chat.getByRole("button", { name: /^Helmi.*\. Switch Heinzel$/ });
  await phoneFace.waitFor({ timeout: 60_000 });
  await accessible('[aria-label="Chat"] .chat-panel-header');
  await phoneFace.click();
  await page.getByRole("dialog", { name: "Your Heinzels" }).waitFor();
  await accessible('[role="dialog"]');
  await page.keyboard.press("Escape");
  await look.click();
  await inside.waitFor();
  await accessible('[aria-label="Inside Helmi"]');
  await look.click();
  await inside.waitFor({ state: "detached" });
  await phoneFace.waitFor();
  assert.deepEqual(errors, []);
  process.stdout.write(`${JSON.stringify({ oneChat: "verified" })}\n`);
} catch (error) {
  const visible = await page.evaluate(() => document.body.innerText.slice(0, 2000)).catch(() => "");
  process.stderr.write(`${String(error)}\n${visible}`.replaceAll(decodeURIComponent(token), "<redacted-session>"));
  process.exitCode = 1;
} finally {
  await browser.close();
}
