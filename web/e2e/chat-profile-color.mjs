import assert from "node:assert/strict";
import { chromium } from "playwright-core";
import { appTakesInput, openAppWithSetupClosed, openDetails } from "./chat-ready.mjs";

const url = new URL(process.argv[2]);
const token = /(?:^#|&)token=([^&]+)/.exec(url.hash)?.[1] ?? "";
url.pathname = "/heinzel";
url.searchParams.set("chat", process.argv[3]);
const browser = await chromium.launch({ headless: true });
const context = await browser.newContext({ serviceWorkers: "block", viewport: { width: 1280, height: 900 } });
const page = await context.newPage();
try {
  await openAppWithSetupClosed(page, url);
  const message = page.getByLabel(/^Message /);
  // The face in the chat's header sits in the switcher button, which carries the name (ADR 0157).
  const header = page
    .getByRole("complementary", { name: "Chat" })
    .getByRole("button", { name: /^Original.*\. Switch Heinzel$/ })
    .locator('svg[data-view="bust"]');
  const hatFill = '[fill="#1E88E5"]';
  const checkHeader = async (hatBlue) => {
    await header.waitFor({ timeout: 30000 });
    const view = await header.getAttribute("data-view");
    assert.equal(view, "bust");
    // Chosen look: old, long beard, rose shirt, scarf; the hat is green before the change and blue after it. The face
    // is decoration inside the switcher button, so the look is read from its data and its drawing.
    assert.equal(await header.getAttribute("data-age"), "old");
    assert.equal(await header.getAttribute("data-beard"), "long");
    assert.equal(await header.getAttribute("data-shirt"), "rose");
    assert.match((await header.getAttribute("data-accessories")) ?? "", /\bscarf\b/);
    assert.ok((await header.locator('[fill="#D9567C"]').count()) > 0, "the rose shirt is drawn");
    assert.equal(await header.getAttribute("data-hat"), hatBlue ? "blue" : "green");
    assert.equal((await header.locator(hatFill).count()) > 0, hatBlue);
    assert.ok((await header.locator('[fill="#43A047"]').count()) > 0 !== hatBlue);
  };
  const chatTab = page.getByRole("tab", { name: "Chat", exact: true });
  await message.or(chatTab).first().waitFor({ timeout: 30000 });
  if (!(await message.isVisible())) await chatTab.click();
  await checkHeader(false);
  await openDetails(page);
  await message.fill("Make the hat blue, keep my other preferences");
  await page.getByRole("button", { name: "Send" }).click();
  // The Heinzel's page: the look editor of Meet your first Heinzelmännchen, and the chat's suggestion with Use it.
  const editor = page.getByRole("region", { name: "Look and name" });
  const suggestion = editor.getByText(/^Suggested in chat: /);
  await suggestion.waitFor({ timeout: 30000 });
  const hat = () =>
    editor.getByRole("radiogroup", { name: "Hat" }).getByRole("radio", { checked: true }).getAttribute("aria-label");
  assert.equal(await hat(), "Green");
  const saved = page.waitForResponse(
    (response) => new URL(response.url()).pathname === "/api/heinzel/profile" && response.request().method() === "POST",
  );
  await editor.getByRole("button", { name: "Use it" }).click();
  assert.equal((await saved).status(), 200);
  await editor.getByRole("button", { name: "Undo" }).waitFor();
  assert.equal(await hat(), "Blue");
  // hz says who this is only after About was pressed, as on a slow machine: setup must not come over the page of someone
  // it knew before the reload, and close the menu under their hand.
  let pressed;
  const about = new Promise((resolve) => {
    pressed = resolve;
  });
  const held = async (route) => {
    await about;
    await route.continue();
  };
  await page.route("**/api/org/show", held, { times: 1 });
  await page.reload();
  await appTakesInput(page);
  await message.or(chatTab).first().waitFor({ timeout: 30000 });
  if (!(await message.isVisible())) await chatTab.click();
  await openDetails(page);
  pressed();
  assert.equal(await hat(), "Blue");
  await checkHeader(true);
  const avatar = editor.getByRole("img", { name: /, as it looks now/ });
  assert.ok((await avatar.locator('[fill="#1E88E5"]').count()) > 0);
  // Phone width: the header avatar stays visible next to the name.
  await page.setViewportSize({ width: 375, height: 812 });
  await page.reload();
  await appTakesInput(page);
  await message.or(chatTab).first().waitFor({ timeout: 30000 });
  if (!(await message.isVisible())) await chatTab.click();
  await checkHeader(true);
  const box = await header.boundingBox();
  assert.ok(box && box.width > 16 && box.x >= 0 && box.x + box.width <= 375);
  // Phone, Chat tab on /heinzel: creating a Heinzel from the chat switcher changes only the query, and still shows
  // the draft on the Page tab.
  const plain = new URL(url.href);
  plain.searchParams.delete("chat");
  await openAppWithSetupClosed(page, plain);
  await chatTab.click();
  await page
    .getByRole("complementary", { name: "Chat" })
    .getByRole("button", { name: /\. Switch Heinzel$/ })
    .click();
  await page.getByRole("dialog", { name: "Your Heinzels" }).getByRole("button", { name: "New Heinzel" }).click();
  await page.waitForURL((next) => next.searchParams.get("create") === "1", { timeout: 10000 });
  const pageTab = page.getByRole("tab", { name: "Page", exact: true });
  const draft = page.getByText("Your new Heinzel", { exact: true });
  await draft.waitFor({ timeout: 10000 });
  const draftInView = async () => {
    const at = await draft.boundingBox();
    return Boolean(at && at.y >= 0 && at.y + at.height <= 812);
  };
  const until = Date.now() + 10000;
  while (Date.now() < until && !((await pageTab.getAttribute("aria-selected")) === "true" && (await draftInView())))
    await page.waitForTimeout(200);
  assert.equal(await pageTab.getAttribute("aria-selected"), "true", "the draft opens the Page tab");
  assert.ok(await draftInView(), "the draft is in view");
  assert.equal(new URL(page.url()).pathname, "/heinzel");
  console.log(JSON.stringify({ completed: true }));
} catch (error) {
  process.stderr.write(`${String(error).replaceAll(decodeURIComponent(token), "<redacted-session>")}\n`);
  process.exitCode = 1;
} finally {
  await context.close();
  await browser.close();
}
