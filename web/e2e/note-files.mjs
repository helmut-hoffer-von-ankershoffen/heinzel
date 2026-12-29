// Files and pictures in notes (ADR 0266) against a real isolated `hz ui`: a picture stands in the note and opens large,
// a file opens by its name, one that is not there says how it is, and the editor puts one in. On a phone and at a desk,
// light and dark, with axe on each state. HZ_NOTE_FILES_PICTURES: a folder for pictures.
import assert from "node:assert/strict";
import { mkdirSync, readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { chromium } from "playwright-core";
import { openAppWithSetupClosed } from "./chat-ready.mjs";
import { scaled } from "./timing.mjs";

const require = createRequire(import.meta.url);
const axe = readFileSync(require.resolve("axe-core/axe.min.js"), "utf8");
const pictures = process.env.HZ_NOTE_FILES_PICTURES;
if (pictures) mkdirSync(pictures, { recursive: true });
const notes = JSON.parse(process.argv[3] ?? "{}");
const PHONE = { viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true };
const DESK = { viewport: { width: 1280, height: 900 } };
const SIZES = [
  { name: "phone", ...PHONE, colorScheme: "light" },
  { name: "phone-dark", ...PHONE, colorScheme: "dark" },
  { name: "desk", ...DESK, colorScheme: "light" },
  { name: "desk-dark", ...DESK, colorScheme: "dark" },
];

const browser = await chromium.launch({ headless: true });

async function walk({ name, ...options }, last) {
  const context = await browser.newContext({ ...options, timezoneId: "Europe/Lisbon" });
  const page = await context.newPage();
  page.setDefaultTimeout(scaled(20_000));
  const [errors, outside] = [[], []];
  page.on("pageerror", (error) => errors.push(String(error)));
  page.on("request", (request) => {
    if (request.url().includes("example.org")) outside.push(request.url());
  });
  const open = async (path) => {
    const url = new URL(process.argv[2] ?? "");
    url.pathname = path;
    await openAppWithSetupClosed(page, url);
  };
  const button = (label, exact = true) => page.getByRole("button", { name: label, exact });
  const sound = async (state, within = "main") => {
    await page.evaluate(axe);
    const found = await page.evaluate(async (box) => {
      const { violations } = await window.axe.run(document.querySelector(box), {
        runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"] },
      });
      return violations.map((one) => `${one.id}: ${one.nodes.map((node) => node.target.join(" ")).join("; ")}`);
    }, within);
    assert.deepEqual(found, [], `axe on ${state}, ${name}`);
    const wide = await page.evaluate(
      (box) =>
        [...document.querySelectorAll(`${box} *`)].filter((one) => one.getBoundingClientRect().right > innerWidth + 0.5)
          .length,
      within,
    );
    assert.equal(wide, 0, `${state} fits the ${name}`);
    if (pictures) await page.screenshot({ path: `${pictures}/${name}-${state}.jpg`, type: "jpeg", quality: 88 });
  };

  await open(`/heinzel/note/${notes.trip}`);
  const picture = page.getByRole("main").getByRole("img", { name: "Photo.png" });
  await picture.waitFor();
  assert.ok(await picture.evaluate((image) => image.decode().then(() => image.naturalWidth === 1200)));
  await page.getByText("is called New name.txt now").waitFor();
  await page.getByText("Several files have this name: Garden/Plan.txt, Trip/Plan.txt.").waitFor();
  await page.getByText("There is no such file in Files.").waitFor();
  await page.getByText("It was deleted.").waitFor();
  await sound("note");
  await page.getByText("It was deleted.").scrollIntoViewIfNeeded();
  await sound("states");

  await button("Look at Photo.png").click();
  const dialog = page.getByRole("dialog");
  await dialog.getByRole("img", { name: "Photo.png" }).waitFor();
  await dialog.getByRole("button", { name: "Save" }).waitFor();
  await sound("large", "dialog");
  await page.keyboard.press("Escape");
  await dialog.waitFor({ state: "detached" });
  assert.ok(await button("Look at Photo.png").evaluate((one) => one === document.activeElement), "the focus is back");

  await button("Look at Packing list.txt").click();
  await dialog.getByText("Lamp").waitFor();
  const saved = page.waitForEvent("download");
  await dialog.getByRole("button", { name: "Save" }).click();
  assert.equal((await saved).suggestedFilename(), "Packing list.txt");
  await dialog.getByRole("button", { name: "Close" }).click();
  await button("Look at the maps, Packed.zip").click();
  await dialog.getByText(/hz can't read Office files and archives yet/).waitFor();
  await sound("cannot-show", "dialog");
  await dialog.getByRole("button", { name: "Close" }).click();
  if (last) {
    await button("Bring back Letter.txt").click();
    await button("Look at Letter.txt").waitFor();
  }

  await open(`/heinzel/note/${notes.marked}`);
  await picture.waitFor();
  await sound("marked");

  await open("/heinzel/notes");
  await page
    .getByText("Look: ")
    .or(page.getByText(/A week in Porto\. Photo\.png/))
    .first()
    .waitFor();
  await sound("list");
  await page.getByText("Boat", { exact: true }).click();
  await page.getByText("It is on birch.").waitFor();
  assert.equal(await picture.count(), 0, "a picture of this Mac is never shown for one of another");
  await sound("elsewhere");

  await open("/heinzel/notes");
  await button("New note").click();
  await page.getByRole("textbox", { name: "Title" }).fill(`Walk ${name}`);
  const text = page.getByRole("textbox", { name: "Text", exact: true });
  await text.fill("What we saw:");
  await button("Put a file in").click();
  await dialog.getByRole("button", { name: /Photo\.png/ }).waitFor();
  await sound("pick", "dialog");
  await dialog.getByRole("searchbox").fill("phot");
  await dialog.getByRole("button", { name: /Plan/ }).first().waitFor({ state: "detached" });
  await dialog.getByRole("button", { name: /Photo\.png/ }).click();
  assert.equal(await text.inputValue(), "What we saw:\n\n![[Photo.png]]\n\n");
  await page.keyboard.type("Nice.");
  assert.equal(await text.inputValue(), "What we saw:\n\n![[Photo.png]]\n\nNice.", "one writes on behind it");
  await sound("editor");
  await button("Save").click();
  await picture.waitFor();
  await sound("saved");
  await button("Edit").click();
  await button("Put a file in").click();
  await dialog.getByRole("button", { name: /Packing list\.txt/ }).click();
  assert.match(
    await text.inputValue(),
    /^What we saw:[\s\S]*Nice\.\[\[[^\]]*Packing list\.txt\]\]$/,
    "it is at the end",
  );
  await button("Cancel").click();
  await picture.waitFor();
  assert.deepEqual(errors, []);
  assert.deepEqual(outside, [], "nothing is loaded from the web address in a note");
  await context.close();
}

try {
  for (const [at, size] of SIZES.entries()) await walk(size, at === SIZES.length - 1);
  console.log(JSON.stringify({ noteFiles: "verified" }));
} finally {
  await browser.close();
}
