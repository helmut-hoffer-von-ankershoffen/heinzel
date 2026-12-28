// A chat with a Heinzel that lives on another computer (ADR 0243), at two real `hz` with a wire between them: the press
// at birch, the chat at larch, a card, the wire cut before and during an answer, and the switch off. argv: larch's
// address, birch's, the address that cuts and mends the wire, the engine, and an optional folder for pictures.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { join } from "node:path";
import { chromium, webkit } from "playwright-core";
import { heinzelComposer, openAppWithSetupClosed, pressOnCard } from "./chat-ready.mjs";
import { scaled } from "./timing.mjs";

const require = createRequire(import.meta.url);
const [larch, birch, wire, engine = "chromium", shots] = process.argv.slice(2);
const axe = readFileSync(require.resolve("axe-core/axe.min.js"), "utf8");
const browser = await (engine === "webkit" ? webkit : chromium).launch({ headless: true });
const errors = [];
const refused = [];
const patience = { timeout: scaled(30000) };

async function app(address, path) {
  const context = await browser.newContext({ serviceWorkers: "block", viewport: { width: 1280, height: 860 } });
  const page = await context.newPage();
  page.on("pageerror", (error) => errors.push(String(error)));
  page.on("response", async (response) => {
    // Away is 424. Anything else that is not an answer: this page asked for what does not go from here.
    if (!response.url().includes("/api/there/") || response.ok() || response.status() === 424) return;
    const { code } = await response.json().catch(() => ({}));
    if (code !== "chats-closed") refused.push(`${response.status()} ${code} ${new URL(response.url()).pathname}`);
  });
  const url = new URL(address);
  url.pathname = path;
  await openAppWithSetupClosed(page, url);
  return page;
}

async function accessible(page, selector) {
  await page.evaluate(axe);
  const found = await page.evaluate(async (selector) => {
    const run = await window.axe.run(document.querySelector(selector), {
      runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"] },
    });
    return run.violations.map(
      (each) => `${each.id}: ${each.help} ${each.nodes.map((node) => node.target.join(" ")).join("; ")}`,
    );
  }, selector);
  assert.deepEqual(found, [], `axe in ${selector}`);
}

const tell = async (what) => assert.equal((await fetch(`${wire}/${what}`, { method: "POST" })).status, 200, what);
const picture = async (page, name) => shots && (await page.screenshot({ path: join(shots, `${engine}-${name}.png`) }));

async function workspaces(page) {
  const url = new URL(page.url());
  url.searchParams.set("settings", "workspaces");
  await page.goto(url.href);
  return page.getByRole("region", { name: "Workspaces" });
}

try {
  // Nothing is open before the press, and the way to the switch stands where one looks for it.
  const here = await app(larch, "/heinzel");
  const row = here
    .getByRole("main")
    .getByRole("link", { name: /^New Heinzel|^Helmi/ })
    .last();
  await row.waitFor(patience);
  assert.match(await row.getAttribute("href"), /^http/);
  const card = (await workspaces(here)).getByRole("article", { name: "birch" });
  await card.getByText(/switch on “Open my chats from larch”/).waitFor(patience);
  await picture(here, "1-larch-before");

  // The one press, at birch.
  const there = await app(birch, "/heinzel");
  const lets = (await workspaces(there)).getByRole("switch", { name: "Open my chats from larch" });
  await lets.waitFor(patience);
  assert.equal(await lets.getAttribute("aria-checked"), "false");
  await lets.click();
  await there.getByRole("switch", { name: "Open my chats from larch", checked: true }).waitFor(patience);
  await accessible(there, "[role=dialog]");
  await picture(there, "2-birch-pressed");
  await there.close(); // its window goes through the wire as well
  await card.getByRole("switch", { name: "Open the chats of birch here", checked: true }).waitFor(patience);
  await picture(here, "3-larch-open");

  // From larch's list into the chat.
  await here.goto(new URL("/heinzel", here.url()).href);
  const link = here.getByRole("main").locator('a[href^="?chat="]');
  await link.waitFor(patience);
  await picture(here, "4-list");
  await link.click();
  const chat = here.getByRole("complementary", { name: "Chat" });
  await chat.getByRole("button", { name: /On birch\. Switch Heinzel$/ }).waitFor(patience);
  const field = heinzelComposer(here);
  const send = async (words) => {
    await field.fill(words);
    await field.press("Enter");
  };
  await send("Hello from larch");
  await chat.getByText(/^You said Hello from larch\./).waitFor(patience);
  await accessible(here, "aside[aria-label=Chat]");
  await picture(here, "5-chat");

  // A card: pressed here, done there.
  await send("There is a bug in the export");
  const yes = chat.getByRole("button", { name: "File the work item" });
  await yes.waitFor(patience);
  await picture(here, "6-card");
  await pressOnCard(yes);
  await yes.waitFor({ state: "detached", ...patience });
  await picture(here, "7-done");

  // The other computer goes to sleep: what is written waits, and goes over once.
  await tell("cut");
  await send("Water the garden");
  const waits = chat.getByRole("region", { name: "On birch" });
  await waits.getByText("Goes to birch when it is back").waitFor(patience);
  await waits.getByText(/birch is not there now/).waitFor(patience);
  await accessible(here, "aside[aria-label=Chat]");
  await picture(here, "8-away");
  // Also in a window that opens while it is away.
  await here.reload();
  await chat.getByText("Water the garden").waitFor(patience);
  await picture(here, "9-away-reloaded");
  await tell("mend");
  await chat.getByText(/^You said Water the garden\./).waitFor({ timeout: scaled(60000) });
  await waits.waitFor({ state: "detached", ...patience });
  assert.equal(await chat.getByText("Water the garden", { exact: true }).count(), 1);
  await picture(here, "10-back");

  // The network breaks off in the middle of an answer.
  await tell("hold");
  await send("Tell me something long");
  await chat.locator("[data-growing], [data-chat]").first().waitFor(patience);
  await tell("began");
  await tell("cut");
  await tell("go");
  await waits.getByText(/birch is not there now/).waitFor(patience);
  await picture(here, "11-cut");
  await tell("mend");
  await chat.getByText(/^You said Tell me something long\./).waitFor({ timeout: scaled(60000) });
  assert.equal(await chat.getByText("Tell me something long", { exact: true }).count(), 1);
  assert.equal(await chat.getByRole("alert").count(), 0);

  // On a phone.
  await here.setViewportSize({ width: 390, height: 844 });
  await picture(here, "12-phone");
  await here.setViewportSize({ width: 1280, height: 860 });

  // Off at birch: the conversation leaves the screen at larch.
  const home = await app(birch, "/heinzel");
  await (await workspaces(home)).getByRole("switch", { name: "Open my chats from larch", checked: true }).click();
  await chat.getByText("The chats of birch don’t open here now.").waitFor(patience);
  assert.equal(await chat.getByText(/You said/).count(), 0);
  await picture(here, "13-off");
  assert.deepEqual(errors, []);
  assert.deepEqual(refused, []);
  console.log(JSON.stringify({ done: true }));
} catch (error) {
  for (const [at, context] of browser.contexts().entries())
    for (const page of context.pages()) await picture(page, `failed-${at}`);
  throw error;
} finally {
  await browser.close();
}
