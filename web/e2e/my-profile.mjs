// "My profile" against a real isolated `hz ui`: the person writes what they want of every Heinzel, saves it, takes the
// change back, is asked before unsaved words are lost, and finds the page in the search. On a phone and at a desk, with
// axe on each state. HZ_PROFILE_PICTURES: a folder for pictures.
import assert from "node:assert/strict";
import { mkdirSync, readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { chromium } from "playwright-core";
import { openAppWithSetupClosed } from "./chat-ready.mjs";
import { scaled } from "./timing.mjs";

const require = createRequire(import.meta.url);
const axe = readFileSync(require.resolve("axe-core/axe.min.js"), "utf8");
const pictures = process.env.HZ_PROFILE_PICTURES;
if (pictures) mkdirSync(pictures, { recursive: true });
const SIZES = [
  { name: "phone", viewport: { width: 390, height: 844 }, colorScheme: "light", hasTouch: true, isMobile: true },
  { name: "computer", viewport: { width: 1440, height: 1000 }, colorScheme: "light" },
  { name: "dark", viewport: { width: 1440, height: 1000 }, colorScheme: "dark" },
];
const WISHES = `## How to talk to me

Short answers first, details when I ask.

## What I like

Trains before planes, small shops, recipes without meat.

## Leave out

No emojis, no praise.`;
const line = (heinzel, name, words, marked = false) => ({ heinzel, name, words, line: `- ${words}`, marked });
const NOTED = [
  line("hz-1", "Helmi", "Rides a red bicycle to work"),
  line("hz-1", "Helmi", "Likes lists better than long texts"),
  line("hz-2", "Bo", "Sings alto in a choir", true),
];

const browser = await chromium.launch({ headless: true });

async function walk({ name, ...options }) {
  const context = await browser.newContext({ ...options, timezoneId: "Europe/Berlin" });
  const page = await context.newPage();
  page.setDefaultTimeout(scaled(20_000));
  const errors = [];
  page.on("pageerror", (error) => errors.push(String(error)));
  // No Heinzel has written anything in this hz, so what two of them noted is made up here.
  await page.route("**/api/heinzel/person-profile-lines", (route) => route.fulfill({ json: { lines: NOTED } }));
  // Where a test keeps its files is nothing for a picture. At the end a note of the same name is in the way.
  let beside = null;
  await page.route(/\/api\/heinzel\/person-profile(-save|-undo)?$/, async (route) => {
    const response = await route.fetch();
    const now = await response.json();
    await route.fulfill({ response, json: { ...now, beside, file: "/Users/ada/Heinzel/Notes/larch/My profile.md" } });
  });
  const url = new URL(process.argv[2] ?? "");
  url.pathname = "/profile";
  await openAppWithSetupClosed(page, url);

  const part = page.getByRole("region", { name: "What I want of every Heinzel" });
  const field = part.getByRole("textbox", { name: "What I want of every Heinzel" });
  const button = (label) => part.getByRole("button", { name: label });
  const sound = async (state) => {
    await page.evaluate(axe);
    const found = await page.evaluate(async () => {
      const { violations } = await window.axe.run(document.querySelector("main"), {
        runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"] },
      });
      return violations.map((one) => `${one.id}: ${one.nodes.map((node) => node.target.join(" ")).join("; ")}`);
    });
    assert.deepEqual(found, [], `axe on ${state}, ${name}`);
    const wide = await part.evaluate(
      (box) =>
        [...box.querySelectorAll("*")].filter((one) => one.getBoundingClientRect().right > innerWidth + 0.5).length,
    );
    assert.equal(wide, 0, `${state} fits the ${name}`);
    if (pictures) await page.screenshot({ path: `${pictures}/${name}-${state}.jpg`, type: "jpeg", quality: 88 });
  };

  await field.waitFor();
  await sound("empty");
  await button("How to talk to me").click();
  assert.equal(await field.inputValue(), "## How to talk to me\n\n");
  assert.ok(await field.evaluate((box) => box === document.activeElement), "the words go on below the heading");

  await field.fill("x".repeat(4312));
  await part.getByText("312 letters too many").waitFor();
  assert.ok(await button("Save").isDisabled(), "too much can't be saved");

  await field.fill("Be kind.");
  await button("Save").click();
  await part.getByText(/^Saved\. /).waitFor();
  await field.fill(WISHES);
  // By the keyboard alone: from the text to Save.
  await field.press("Tab");
  await page.keyboard.press("Enter");
  await part.getByText(/^Saved\. /).waitFor();
  await field.evaluate((box) => {
    box.blur();
    box.scrollTop = 0;
  });
  await page.evaluate(() => document.querySelector("main")?.scrollTo(0, 0));
  await sound("written");

  await button("Undo the last change").click();
  await part.getByText("It is as it was before.").waitFor();
  assert.equal(await field.inputValue(), "Be kind.");

  await button("Look at them").click();
  await part.getByText("Sings alto in a choir").scrollIntoViewIfNeeded();
  await sound("noted");
  await button("Not now").click();

  // Words that are not saved: another page asks first. The search finds this page by what people call it.
  await field.fill("Not saved yet.");
  const search = page.getByRole("combobox", { name: /search/i }).first();
  const look = async (word) => {
    await page.keyboard.press("ControlOrMeta+k");
    await search.waitFor();
    await search.fill(word);
  };
  await look("Doctor");
  await page.getByRole("option").first().click();
  const leave = page.getByRole("alertdialog", { name: "Leave without saving?" });
  await leave.waitFor();
  if (pictures) await page.screenshot({ path: `${pictures}/${name}-leaving.jpg`, type: "jpeg", quality: 88 });
  await leave.getByRole("button", { name: "Leave", exact: true }).click();
  await page.waitForURL((now) => now.pathname !== "/profile");
  await look("Geschmack");
  await page.getByRole("option", { name: /My profile/ }).click();
  await field.waitFor();
  assert.equal(await field.inputValue(), "Be kind.", "only what was saved is kept");

  // Empty again for the next size.
  await field.fill("");
  await button("Save").click();
  await part.getByText(/^Saved\. /).waitFor();

  // The way to that note stays while words are unsaved, and its text comes before them.
  beside = { note: "n-1", text: "I ride a red bicycle.", version: "v-note" };
  await page.reload();
  await field.fill("Short answers.");
  await button("Put it into the field").waitFor();
  await sound("in-the-way");
  await button("Put it into the field").click();
  assert.equal(await field.inputValue(), "I ride a red bicycle.\n\nShort answers.");
  assert.deepEqual(errors, []);
  await context.close();
}

try {
  for (const size of SIZES) await walk(size);
  console.log(JSON.stringify({ myProfile: "verified" }));
} finally {
  await browser.close();
}
